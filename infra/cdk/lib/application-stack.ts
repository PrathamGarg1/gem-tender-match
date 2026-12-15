import * as path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  CfnOutput,
  Duration,
  RemovalPolicy,
  Stack,
  Validations,
  type StackProps,
} from 'aws-cdk-lib';
import * as acm from 'aws-cdk-lib/aws-certificatemanager';
import * as cloudtrail from 'aws-cdk-lib/aws-cloudtrail';
import * as cloudwatch from 'aws-cdk-lib/aws-cloudwatch';
import * as cwActions from 'aws-cdk-lib/aws-cloudwatch-actions';
import * as ec2 from 'aws-cdk-lib/aws-ec2';
import * as elbv2 from 'aws-cdk-lib/aws-elasticloadbalancingv2';
import * as targets from 'aws-cdk-lib/aws-elasticloadbalancingv2-targets';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as logs from 'aws-cdk-lib/aws-logs';
import * as route53 from 'aws-cdk-lib/aws-route53';
import * as route53Targets from 'aws-cdk-lib/aws-route53-targets';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as s3assets from 'aws-cdk-lib/aws-s3-assets';
import * as sns from 'aws-cdk-lib/aws-sns';
import * as subscriptions from 'aws-cdk-lib/aws-sns-subscriptions';
import * as ssm from 'aws-cdk-lib/aws-ssm';
import type { Construct } from 'constructs';
import { APP_NAME, CONTAINER_PORT, isBurstable, names, type DeploymentConfig } from './config.js';
import type { StatefulStack } from './stateful-stack.js';

const HERE = path.dirname(fileURLToPath(import.meta.url));
export const INSTANCE_ASSET_DIR = path.join(HERE, '..', 'instance');
export const METRICS_NAMESPACE = 'OnBusinessGem';

export interface ApplicationStackProps extends StackProps {
  readonly config: DeploymentConfig;
  readonly stateful: StatefulStack;
}

export class ApplicationStack extends Stack {
  private readonly zones: string[];
  readonly instance: ec2.IInstance;
  readonly loadBalancer: elbv2.IApplicationLoadBalancer;
  readonly alarmTopic: sns.ITopic;

  constructor(scope: Construct, id: string, props: ApplicationStackProps) {
    super(scope, id, props);
    const c = props.config;
    this.zones = [c.availabilityZone, c.secondAvailabilityZone];
    const s = props.stateful;
    const n = names(c.envName);
    const appEnv = c.envName === 'prod' ? 'production' : 'development';

    // Public subnets only: the instance reaches GeM and AWS APIs through its Elastic IP.
    const vpc = new ec2.Vpc(this, 'Vpc', {
      ipAddresses: ec2.IpAddresses.cidr(c.vpcCidr),
      availabilityZones: [c.availabilityZone, c.secondAvailabilityZone],
      natGateways: 0,
      subnetConfiguration: [{ name: 'public', subnetType: ec2.SubnetType.PUBLIC, cidrMask: 24 }],
      restrictDefaultSecurityGroup: true,
    });

    const albSg = new ec2.SecurityGroup(this, 'AlbSg', {
      vpc,
      description: 'Public HTTPS load balancer',
      allowAllOutbound: false,
    });
    albSg.addIngressRule(ec2.Peer.anyIpv4(), ec2.Port.tcp(443), 'HTTPS from anywhere');
    albSg.addIngressRule(ec2.Peer.anyIpv4(), ec2.Port.tcp(80), 'HTTP redirect to HTTPS');
    const instanceSg = new ec2.SecurityGroup(this, 'InstanceSg', {
      vpc,
      description: 'Application instance: app port from the load balancer only, no SSH',
      allowAllOutbound: true,
    });
    instanceSg.addIngressRule(
      albSg,
      ec2.Port.tcp(CONTAINER_PORT),
      'App port from the load balancer',
    );
    albSg.addEgressRule(instanceSg, ec2.Port.tcp(CONTAINER_PORT), 'To the application instance');

    // Log groups with short, explicit retention.
    const retention = c.logRetentionDays as logs.RetentionDays;
    const logRemoval = c.retainState ? RemovalPolicy.RETAIN : RemovalPolicy.DESTROY;
    const appLogs = new logs.LogGroup(this, 'AppLogs', {
      logGroupName: `/${APP_NAME}/${c.envName}/app`,
      retention,
      removalPolicy: logRemoval,
    });
    const systemLogs = new logs.LogGroup(this, 'SystemLogs', {
      logGroupName: `/${APP_NAME}/${c.envName}/system`,
      retention,
      removalPolicy: logRemoval,
    });
    const metricLogs = new logs.LogGroup(this, 'MetricLogs', {
      logGroupName: `/${APP_NAME}/${c.envName}/metrics`,
      retention: logs.RetentionDays.ONE_WEEK,
      removalPolicy: logRemoval,
    });

    const imageTag = new ssm.StringParameter(this, 'ImageTag', {
      parameterName: n.imageTagParameter,
      description: 'Deployed application image tag; set by scripts/deploy/update_instance.sh',
      stringValue: 'none',
    });

    const role = new iam.Role(this, 'InstanceRole', {
      assumedBy: new iam.ServicePrincipal('ec2.amazonaws.com'),
      description: 'OnBusiness Tender Match application instance',
      managedPolicies: [iam.ManagedPolicy.fromAwsManagedPolicyName('AmazonSSMManagedInstanceCore')],
    });
    this.grantRuntime(role, c, s, { appLogs, systemLogs, metricLogs, imageTag });

    const instanceFiles = new s3assets.Asset(this, 'InstanceFiles', { path: INSTANCE_ASSET_DIR });
    instanceFiles.grantRead(role);

    const cognitoDomain = `${c.cognitoDomainPrefix}.auth.${this.region}.amazoncognito.com`;
    const stackEnv: Record<string, string> = {
      ENV_NAME: c.envName,
      AWS_REGION: this.region,
      BUCKET: s.bucket.bucketName,
      KMS_KEY_ARN: s.key.keyArn,
      REPOSITORY_URI: s.repository.repositoryUri,
      IMAGE_TAG_PARAMETER: n.imageTagParameter,
      DATA_VOLUME_ID: s.dataVolume.volumeId,
      LOG_GROUP_APP: appLogs.logGroupName,
      LOG_GROUP_SYSTEM: systemLogs.logGroupName,
      LOG_GROUP_METRICS: metricLogs.logGroupName,
      METRICS_NAMESPACE,
      USER_POOL_ID: s.userPool.userPoolId,
      COGNITO_CLIENT_ID: s.userPoolClient.userPoolClientId,
      COGNITO_DOMAIN: cognitoDomain,
      JOB_TOKEN_SECRET_ARN: s.jobTokenSecret.secretArn,
      REQUEST_SECRET_ARN: s.requestSecret.secretArn,
      API_DOMAIN: c.domainName,
      BEDROCK_REGION: c.bedrockRegion,
      BEDROCK_MODEL_ID: c.bedrockModelId,
      SSM_PREFIX: n.prefix,
    };
    const userData = ec2.UserData.forLinux();
    userData.addCommands(
      'set -euo pipefail',
      'install -d -m 0755 /etc/onbusiness-gem /opt/onbusiness-gem',
      "cat > /etc/onbusiness-gem/stack.env <<'STACKENV'",
      ...Object.entries(stackEnv).map(([key, value]) => `${key}=${value}`),
      'STACKENV',
      'chmod 0644 /etc/onbusiness-gem/stack.env',
    );
    const zip = userData.addS3DownloadCommand({
      bucket: instanceFiles.bucket,
      bucketKey: instanceFiles.s3ObjectKey,
      localFile: '/opt/onbusiness-gem/instance.zip',
    });
    userData.addCommands(
      'rm -rf /opt/onbusiness-gem/instance',
      `python3 -m zipfile -e ${zip} /opt/onbusiness-gem/instance`,
      'chmod 0755 /opt/onbusiness-gem/instance/*.sh',
      '/opt/onbusiness-gem/instance/install.sh',
    );

    const subnet = vpc.publicSubnets.find((sn) => sn.availabilityZone === c.availabilityZone);
    if (!subnet) throw new Error(`no public subnet in ${c.availabilityZone}`);

    this.instance = new ec2.Instance(this, 'App', {
      vpc,
      vpcSubnets: { subnets: [subnet] },
      instanceType: new ec2.InstanceType(c.instanceType),
      // Resolved by CloudFormation from the public SSM parameter at deploy time, not at synth.
      machineImage: ec2.MachineImage.latestAmazonLinux2023({
        cpuType: ec2.AmazonLinuxCpuType.ARM_64,
      }),
      securityGroup: instanceSg,
      role,
      userData,
      userDataCausesReplacement: true,
      // IMDSv2 only. Docker uses host networking, so instance metadata is one hop away.
      httpTokens: ec2.HttpTokens.REQUIRED,
      httpEndpoint: true,
      httpPutResponseHopLimit: 1,
      associatePublicIpAddress: true,
      detailedMonitoring: false,
      blockDevices: [
        {
          deviceName: '/dev/xvda',
          volume: ec2.BlockDeviceVolume.ebs(c.rootVolumeGiB, {
            volumeType: ec2.EbsDeviceVolumeType.GP3,
            encrypted: true,
            kmsKey: s.key,
            deleteOnTermination: true,
          }),
        },
      ],
    });
    // The instance attaches the retained data volume itself (install.sh). A CloudFormation
    // VolumeAttachment cannot follow a replacement: it would attach the volume to the new
    // instance while the old one still holds it. The new instance waits until CloudFormation
    // terminates the old one, which releases the volume. Volumes attached after launch are
    // not deleted when the instance terminates.

    // Stable outbound identity toward GeM, reassociated on every replacement.
    const eip = new ec2.CfnEIP(this, 'EgressIp', {
      domain: 'vpc',
      tags: [{ key: 'Name', value: `${APP_NAME}-${c.envName}-egress` }],
    });
    new ec2.CfnEIPAssociation(this, 'EgressIpAssociation', {
      allocationId: eip.attrAllocationId,
      instanceId: this.instance.instanceId,
    });

    const zone = route53.HostedZone.fromHostedZoneAttributes(this, 'Zone', {
      hostedZoneId: c.hostedZoneId,
      zoneName: c.hostedZoneName,
    });
    const certificate = c.certificateArn
      ? acm.Certificate.fromCertificateArn(this, 'Certificate', c.certificateArn)
      : new acm.Certificate(this, 'Certificate', {
          domainName: c.domainName,
          validation: acm.CertificateValidation.fromDns(zone),
        });

    const alb = new elbv2.ApplicationLoadBalancer(this, 'Alb', {
      vpc,
      internetFacing: true,
      securityGroup: albSg,
      vpcSubnets: { subnetType: ec2.SubnetType.PUBLIC },
      idleTimeout: Duration.seconds(150),
      dropInvalidHeaderFields: true,
      deletionProtection: c.retainState,
      ipAddressType: c.dualStack ? elbv2.IpAddressType.DUAL_STACK : elbv2.IpAddressType.IPV4,
    });
    this.loadBalancer = alb;
    alb.addRedirect({ sourcePort: 80, targetPort: 443 });
    const https = alb.addListener('Https', {
      port: 443,
      protocol: elbv2.ApplicationProtocol.HTTPS,
      certificates: [certificate],
      sslPolicy: elbv2.SslPolicy.RECOMMENDED_TLS,
      open: false,
    });
    const targetGroup = https.addTargets('App', {
      port: CONTAINER_PORT,
      protocol: elbv2.ApplicationProtocol.HTTP,
      targets: [new targets.InstanceIdTarget(this.instance.instanceId, CONTAINER_PORT)],
      deregistrationDelay: Duration.seconds(30),
      // /ready can stay false until the first admin catalog build; /live keeps the site reachable.
      healthCheck: {
        path: '/v1/health/live',
        healthyHttpCodes: '200',
        interval: Duration.seconds(15),
        timeout: Duration.seconds(5),
        healthyThresholdCount: 2,
        unhealthyThresholdCount: 3,
      },
    });

    new route53.ARecord(this, 'ApiAlias', {
      zone,
      recordName: c.domainName,
      target: route53.RecordTarget.fromAlias(new route53Targets.LoadBalancerTarget(alb)),
    });
    if (c.dualStack) {
      new route53.AaaaRecord(this, 'ApiAliasV6', {
        zone,
        recordName: c.domainName,
        target: route53.RecordTarget.fromAlias(new route53Targets.LoadBalancerTarget(alb)),
      });
    }

    this.alarmTopic = new sns.Topic(this, 'Alarms', {
      displayName: 'OnBusiness Tender Match alarms',
      masterKey: s.key,
      enforceSSL: true,
    });
    if (c.alarmEmail)
      this.alarmTopic.addSubscription(new subscriptions.EmailSubscription(c.alarmEmail));
    this.alarms(c, appEnv, targetGroup);

    if (c.createCloudTrail) {
      const trailBucket = new s3.Bucket(this, 'TrailBucket', {
        encryption: s3.BucketEncryption.S3_MANAGED,
        blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
        enforceSSL: true,
        versioned: true,
        removalPolicy: RemovalPolicy.RETAIN,
        lifecycleRules: [
          { expiration: Duration.days(365), noncurrentVersionExpiration: Duration.days(30) },
        ],
      });
      Validations.of(trailBucket).acknowledge({
        id: 'AwsSolutions-S1',
        reason:
          'This bucket only receives CloudTrail logs; access logging it would need a second log bucket.',
      });
      new cloudtrail.Trail(this, 'Trail', {
        trailName: `${APP_NAME}-${c.envName}`,
        bucket: trailBucket,
        isMultiRegionTrail: true,
        includeGlobalServiceEvents: true,
        enableFileValidation: true,
      });
    }

    new CfnOutput(this, 'ApiUrl', { value: `https://${c.domainName}` });
    new CfnOutput(this, 'InstanceId', { value: this.instance.instanceId });
    new CfnOutput(this, 'EgressIpAddress', { value: eip.ref });
    new CfnOutput(this, 'LoadBalancerDns', { value: this.loadBalancer.loadBalancerDnsName });
    new CfnOutput(this, 'AlarmTopicArn', { value: this.alarmTopic.topicArn });

    this.suppressions(role);
  }

  /** Zones come from configuration so synth never looks them up in the account. */
  override get availabilityZones(): string[] {
    return this.zones;
  }

  private grantRuntime(
    role: iam.Role,
    c: DeploymentConfig,
    s: StatefulStack,
    g: {
      appLogs: logs.LogGroup;
      systemLogs: logs.LogGroup;
      metricLogs: logs.LogGroup;
      imageTag: ssm.StringParameter;
    },
  ): void {
    const n = names(c.envName);
    const objects = (prefix: string) => s.bucket.arnForObjects(`${prefix}*`);
    const prefixes = [
      'extracted-text/',
      'search-index/',
      'sqlite-backups/',
      'diagnostics/redacted/',
    ];
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'AppObjects',
        actions: ['s3:GetObject', 's3:PutObject'],
        resources: prefixes.map(objects),
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'LitestreamRetention',
        actions: ['s3:DeleteObject'],
        resources: [objects('sqlite-backups/')],
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'ListAppPrefixes',
        actions: ['s3:ListBucket'],
        resources: [s.bucket.bucketArn],
        conditions: { StringLike: { 's3:prefix': prefixes.map((p) => `${p}*`) } },
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'AppKey',
        actions: ['kms:Decrypt', 'kms:Encrypt', 'kms:GenerateDataKey'],
        resources: [s.key.keyArn],
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'BedrockModel',
        actions: ['bedrock:InvokeModel'],
        resources: [`arn:aws:bedrock:${c.bedrockRegion}::foundation-model/${c.bedrockModelId}`],
      }),
    );
    const sns = (kind: 'app' | 'endpoint', platform: string, name: string, suffix = '') =>
      `arn:aws:sns:${this.region}:${this.account}:${kind}/${platform}/${name}${suffix}`;
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'PushEndpointsCreate',
        actions: ['sns:CreatePlatformEndpoint'],
        resources: n.snsApplications.map((a) => sns('app', a.platform, a.name)),
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'PushEndpointsUse',
        actions: [
          'sns:GetEndpointAttributes',
          'sns:SetEndpointAttributes',
          'sns:DeleteEndpoint',
          'sns:Publish',
        ],
        resources: n.snsApplications.map((a) => sns('endpoint', a.platform, a.name, '/*')),
      }),
    );
    // In SNS, mobile endpoint operations including Publish can be authorized against
    // the parent application. Scope this to the single deployed Android application.
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'PushAndroidEndpointMaintenance',
        actions: [
          'sns:DeleteEndpoint',
          'sns:GetEndpointAttributes',
          'sns:Publish',
          'sns:SetEndpointAttributes',
        ],
        resources: n.snsApplications
          .filter((a) => a.platform === 'GCM')
          .map((a) => sns('app', a.platform, a.name)),
      }),
    );
    // Explicit statements on the role: grant helpers would write this role into the stateful
    // stack's resource policies and create a cross-stack cycle.
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'AppHmacSecrets',
        actions: ['secretsmanager:GetSecretValue', 'secretsmanager:DescribeSecret'],
        resources: [s.jobTokenSecret.secretArn, s.requestSecret.secretArn],
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'ImagePull',
        actions: [
          'ecr:BatchGetImage',
          'ecr:GetDownloadUrlForLayer',
          'ecr:BatchCheckLayerAvailability',
        ],
        resources: [s.repository.repositoryArn],
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'RegistryLogin',
        actions: ['ecr:GetAuthorizationToken'],
        resources: ['*'],
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'AppParameters',
        actions: ['ssm:GetParameter'],
        resources: [
          g.imageTag.parameterArn,
          ...[...Object.values(n.snsParameters), ...Object.values(n.appSettingsParameters)].map(
            (name) => `arn:aws:ssm:${this.region}:${this.account}:parameter${name}`,
          ),
        ],
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'TuningParameters',
        actions: ['ssm:GetParameters'],
        resources: n.tuningParameters.map(
          (name) => `arn:aws:ssm:${this.region}:${this.account}:parameter${name}`,
        ),
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'Logs',
        actions: ['logs:CreateLogStream', 'logs:PutLogEvents', 'logs:DescribeLogStreams'],
        resources: [g.appLogs, g.systemLogs, g.metricLogs].flatMap((lg) => [
          lg.logGroupArn,
          `${lg.logGroupArn}:log-stream:*`,
        ]),
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'HostMetrics',
        actions: ['cloudwatch:PutMetricData'],
        resources: ['*'],
        conditions: {
          StringLike: { 'cloudwatch:namespace': [METRICS_NAMESPACE, `${METRICS_NAMESPACE}/*`] },
        },
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'AttachDataVolume',
        actions: ['ec2:AttachVolume'],
        resources: [`arn:aws:ec2:${this.region}:${this.account}:volume/${s.dataVolume.volumeId}`],
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'AttachToThisStacksInstance',
        actions: ['ec2:AttachVolume'],
        resources: [`arn:aws:ec2:${this.region}:${this.account}:instance/*`],
        conditions: {
          StringEquals: { 'aws:ResourceTag/aws:cloudformation:stack-name': this.stackName },
        },
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'DataVolumeKeyGrant',
        actions: ['kms:CreateGrant'],
        resources: [s.key.keyArn],
        conditions: { Bool: { 'kms:GrantIsForAWSResource': 'true' } },
      }),
    );
    role.addToPolicy(
      new iam.PolicyStatement({
        sid: 'AgentDescribe',
        actions: ['ec2:DescribeTags', 'ec2:DescribeVolumes'],
        resources: ['*'],
      }),
    );
  }

  private alarms(
    c: DeploymentConfig,
    appEnv: string,
    targetGroup: elbv2.ApplicationTargetGroup,
  ): void {
    const action = new cwActions.SnsAction(this.alarmTopic);
    const add = (alarm: cloudwatch.Alarm) => {
      alarm.addAlarmAction(action);
      alarm.addOkAction(action);
      return alarm;
    };
    const instanceId = this.instance.instanceId;
    const ec2Metric = (metricName: string, statistic = 'Maximum') =>
      new cloudwatch.Metric({
        namespace: 'AWS/EC2',
        metricName,
        dimensionsMap: { InstanceId: instanceId },
        statistic,
        period: Duration.minutes(5),
      });
    const host = (metricName: string, dimensionsMap: Record<string, string> = {}) =>
      new cloudwatch.Metric({
        namespace: `${METRICS_NAMESPACE}/Host`,
        metricName,
        dimensionsMap,
        statistic: 'Maximum',
        period: Duration.minutes(5),
      });
    const app = (metricName: string, statistic: string, period: Duration) =>
      new cloudwatch.Metric({
        namespace: METRICS_NAMESPACE,
        metricName,
        dimensionsMap: { Environment: appEnv },
        statistic,
        period,
      });
    const prefix = `${APP_NAME}-${c.envName}`;

    add(
      new cloudwatch.Alarm(this, 'StatusCheckAlarm', {
        alarmName: `${prefix}-instance-status-check`,
        alarmDescription: 'Instance or system status check failing',
        metric: ec2Metric('StatusCheckFailed'),
        threshold: 1,
        evaluationPeriods: 2,
        comparisonOperator: cloudwatch.ComparisonOperator.GREATER_THAN_OR_EQUAL_TO_THRESHOLD,
        treatMissingData: cloudwatch.TreatMissingData.BREACHING,
      }),
    );
    add(
      new cloudwatch.Alarm(this, 'DataDiskAlarm', {
        alarmName: `${prefix}-data-disk-space`,
        alarmDescription: 'Data volume over 80 percent full',
        metric: host('disk_used_percent', { path: '/var/lib/onbusiness-gem' }),
        threshold: 80,
        evaluationPeriods: 2,
        treatMissingData: cloudwatch.TreatMissingData.BREACHING,
      }),
    );
    add(
      new cloudwatch.Alarm(this, 'MemoryAlarm', {
        alarmName: `${prefix}-memory`,
        alarmDescription: 'Memory use over 90 percent',
        metric: host('mem_used_percent'),
        threshold: 90,
        evaluationPeriods: 3,
        treatMissingData: cloudwatch.TreatMissingData.BREACHING,
      }),
    );
    if (isBurstable(c.instanceType)) {
      add(
        new cloudwatch.Alarm(this, 'CpuCreditAlarm', {
          alarmName: `${prefix}-cpu-credit-balance`,
          alarmDescription: 'Burstable CPU credit balance low',
          metric: ec2Metric('CPUCreditBalance', 'Minimum'),
          threshold: 30,
          comparisonOperator: cloudwatch.ComparisonOperator.LESS_THAN_THRESHOLD,
          evaluationPeriods: 3,
          treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
        }),
      );
      add(
        new cloudwatch.Alarm(this, 'CpuSurplusAlarm', {
          alarmName: `${prefix}-cpu-surplus-charges`,
          alarmDescription: 'Unlimited mode surplus credits are being charged',
          metric: ec2Metric('CPUSurplusCreditsCharged', 'Sum'),
          threshold: 0,
          comparisonOperator: cloudwatch.ComparisonOperator.GREATER_THAN_THRESHOLD,
          evaluationPeriods: 1,
          treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
        }),
      );
    }
    add(
      new cloudwatch.Alarm(this, 'Target5xxAlarm', {
        alarmName: `${prefix}-target-5xx`,
        alarmDescription: 'Application returned more than 10 server errors in 5 minutes',
        metric: targetGroup.metrics.httpCodeTarget(elbv2.HttpCodeTarget.TARGET_5XX_COUNT, {
          period: Duration.minutes(5),
          statistic: 'Sum',
        }),
        threshold: 10,
        evaluationPeriods: 1,
        treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
      }),
    );
    add(
      new cloudwatch.Alarm(this, 'QueueAgeAlarm', {
        alarmName: `${prefix}-oldest-queued-read`,
        alarmDescription: 'A queued tender read has waited more than 15 minutes',
        metric: app('OldestQueuedReadAgeSeconds', 'Maximum', Duration.minutes(5)),
        threshold: 900,
        evaluationPeriods: 2,
        treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
      }),
    );
    add(
      new cloudwatch.Alarm(this, 'JobFailureAlarm', {
        alarmName: `${prefix}-tender-read-failures`,
        alarmDescription: 'More than 20 tender reads failed in an hour',
        metric: app('TenderReadFailures', 'Sum', Duration.hours(1)),
        threshold: 20,
        evaluationPeriods: 1,
        treatMissingData: cloudwatch.TreatMissingData.NOT_BREACHING,
      }),
    );
    add(
      new cloudwatch.Alarm(this, 'StaleBackupAlarm', {
        alarmName: `${prefix}-backup-restore-test`,
        alarmDescription: 'No successful SQLite backup restore test in the last 24 hours',
        // CloudWatch caps an alarm window at one day. The test runs every 12 hours, so 24
        // hourly periods without a success means two consecutive runs failed or never ran.
        metric: app('BackupRestoreTestSucceeded', 'Sum', Duration.hours(1)),
        threshold: 1,
        comparisonOperator: cloudwatch.ComparisonOperator.LESS_THAN_THRESHOLD,
        evaluationPeriods: 24,
        datapointsToAlarm: 24,
        treatMissingData: cloudwatch.TreatMissingData.BREACHING,
      }),
    );
  }

  private suppressions(role: iam.Role): void {
    const ack = (scope: Construct, id: string, reason: string) =>
      Validations.of(scope).acknowledge({ id, reason });
    ack(
      role,
      'AwsSolutions-IAM4',
      'AmazonSSMManagedInstanceCore is the AWS-maintained policy for Session Manager access.',
    );
    ack(
      role,
      'AwsSolutions-IAM5',
      'Wildcards are limited to object keys under exact S3 prefixes, SNS endpoints under the three named platform applications, log streams in the three app log groups, the CDK asset object, PutMetricData constrained by namespace, and read-only ec2 Describe calls the CloudWatch agent needs, and AttachVolume for the one data volume onto instances this stack created.',
    );
    ack(
      this,
      'AwsSolutions-VPC7',
      'VPC flow logs would persist mobile client IP addresses, which the privacy design forbids. The VPC has only an ALB and one instance.',
    );
    ack(
      this,
      'AwsSolutions-ELB2',
      'ALB access logs would persist anonymous mobile client IP addresses and request paths; the privacy scope keeps them disabled.',
    );
    ack(
      this,
      'AwsSolutions-EC28',
      'One instance; detailed monitoring adds cost without changing the 5 minute alarms.',
    );
    ack(
      this,
      'AwsSolutions-EC29',
      'Replacement, not termination protection, is the recovery model: state lives on the retained data volume and S3.',
    );
    ack(
      this,
      'AwsSolutions-EC23',
      'The public load balancer must accept HTTPS (and HTTP for redirect) from the internet.',
    );
  }
}
