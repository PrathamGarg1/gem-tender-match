import {
  CfnOutput,
  Duration,
  RemovalPolicy,
  Size,
  Stack,
  Validations,
  type StackProps,
} from 'aws-cdk-lib';
import * as cognito from 'aws-cdk-lib/aws-cognito';
import * as ec2 from 'aws-cdk-lib/aws-ec2';
import * as ecr from 'aws-cdk-lib/aws-ecr';
import * as iam from 'aws-cdk-lib/aws-iam';
import * as kms from 'aws-cdk-lib/aws-kms';
import * as s3 from 'aws-cdk-lib/aws-s3';
import * as secretsmanager from 'aws-cdk-lib/aws-secretsmanager';
import type { Construct } from 'constructs';
import { APP_NAME, type DeploymentConfig } from './config.js';

export interface StatefulStackProps extends StackProps {
  readonly config: DeploymentConfig;
}

/**
 * Everything that must survive an application stack replacement: encryption key, bucket,
 * image repository, admin user pool, application HMAC secrets and the SQLite data volume.
 */
export class StatefulStack extends Stack {
  readonly key: kms.IKey;
  readonly bucket: s3.IBucket;
  readonly repository: ecr.IRepository;
  readonly userPool: cognito.IUserPool;
  readonly userPoolClient: cognito.IUserPoolClient;
  readonly userPoolDomain: cognito.IUserPoolDomain;
  readonly jobTokenSecret: secretsmanager.ISecret;
  readonly requestSecret: secretsmanager.ISecret;
  readonly dataVolume: ec2.IVolume;

  constructor(scope: Construct, id: string, props: StatefulStackProps) {
    super(scope, id, { ...props, terminationProtection: props.config.retainState });
    const c = props.config;
    const removal = c.retainState ? RemovalPolicy.RETAIN : RemovalPolicy.DESTROY;

    this.key = new kms.Key(this, 'Key', {
      alias: `alias/${APP_NAME}-${c.envName}`,
      description: `OnBusiness Tender Match ${c.envName} data encryption`,
      enableKeyRotation: true,
      removalPolicy: removal,
    });
    // EBS encrypts the attached data volume with this key on the instance's behalf.
    this.key.addToResourcePolicy(
      new iam.PolicyStatement({
        sid: 'AllowEbsUseInThisAccount',
        principals: [new iam.AnyPrincipal()],
        actions: [
          'kms:Encrypt',
          'kms:Decrypt',
          'kms:ReEncrypt*',
          'kms:GenerateDataKey*',
          'kms:CreateGrant',
          'kms:DescribeKey',
        ],
        resources: ['*'],
        conditions: {
          StringEquals: {
            'kms:CallerAccount': this.account,
            'kms:ViaService': `ec2.${this.region}.amazonaws.com`,
          },
        },
      }),
    );

    // CloudWatch alarms publish to the KMS-encrypted alarm topic.
    this.key.addToResourcePolicy(
      new iam.PolicyStatement({
        sid: 'AllowCloudWatchAlarmsToEncryptedTopic',
        principals: [new iam.ServicePrincipal('cloudwatch.amazonaws.com')],
        actions: ['kms:Decrypt', 'kms:GenerateDataKey*'],
        resources: ['*'],
        conditions: { StringEquals: { 'aws:SourceAccount': this.account } },
      }),
    );

    this.bucket = new s3.Bucket(this, 'Data', {
      encryption: s3.BucketEncryption.KMS,
      encryptionKey: this.key,
      bucketKeyEnabled: true,
      blockPublicAccess: s3.BlockPublicAccess.BLOCK_ALL,
      enforceSSL: true,
      minimumTLSVersion: 1.2,
      versioned: true,
      objectOwnership: s3.ObjectOwnership.BUCKET_OWNER_ENFORCED,
      removalPolicy: removal,
      autoDeleteObjects: false,
      lifecycleRules: [
        { id: 'abort-incomplete-uploads', abortIncompleteMultipartUploadAfter: Duration.days(7) },
        {
          id: 'sqlite-backup-restore-points',
          prefix: 'sqlite-backups/',
          noncurrentVersionExpiration: Duration.days(30),
        },
        {
          id: 'old-search-index-versions',
          prefix: 'search-index/',
          noncurrentVersionExpiration: Duration.days(14),
        },
        {
          id: 'extracted-text-versions',
          prefix: 'extracted-text/',
          noncurrentVersionExpiration: Duration.days(7),
        },
        {
          id: 'redacted-diagnostics',
          prefix: 'diagnostics/redacted/',
          expiration: Duration.days(14),
          noncurrentVersionExpiration: Duration.days(1),
        },
      ],
    });

    this.repository = new ecr.Repository(this, 'Images', {
      repositoryName: `${APP_NAME}-${c.envName}`,
      imageScanOnPush: true,
      imageTagMutability: ecr.TagMutability.IMMUTABLE,
      encryption: ecr.RepositoryEncryption.KMS,
      encryptionKey: this.key,
      removalPolicy: removal,
      emptyOnDelete: !c.retainState,
      lifecycleRules: [{ description: 'Keep the latest ten images', maxImageCount: 10 }],
    });

    this.userPool = new cognito.UserPool(this, 'AdminPool', {
      userPoolName: `${APP_NAME}-${c.envName}-admins`,
      selfSignUpEnabled: false,
      signInAliases: { email: true, username: false },
      signInCaseSensitive: false,
      mfa: c.requireMfa ? cognito.Mfa.REQUIRED : cognito.Mfa.OPTIONAL,
      mfaSecondFactor: { otp: true, sms: false },
      passwordPolicy: {
        minLength: 14,
        requireDigits: true,
        requireLowercase: true,
        requireUppercase: true,
        requireSymbols: true,
        tempPasswordValidity: Duration.days(3),
      },
      accountRecovery: cognito.AccountRecovery.EMAIL_ONLY,
      featurePlan: cognito.FeaturePlan.ESSENTIALS,
      deletionProtection: c.retainState,
      removalPolicy: removal,
    });
    new cognito.CfnUserPoolGroup(this, 'AdminsGroup', {
      userPoolId: this.userPool.userPoolId,
      groupName: 'admins',
      description: 'Owner accounts allowed to manage the tender catalog',
    });
    this.userPoolDomain = this.userPool.addDomain('HostedUi', {
      cognitoDomain: { domainPrefix: c.cognitoDomainPrefix },
      managedLoginVersion: cognito.ManagedLoginVersion.CLASSIC_HOSTED_UI,
    });
    this.userPoolClient = this.userPool.addClient('AdminSpa', {
      userPoolClientName: `${APP_NAME}-${c.envName}-admin-spa`,
      generateSecret: false,
      authFlows: { userSrp: false, userPassword: false, adminUserPassword: false, custom: false },
      oAuth: {
        flows: { authorizationCodeGrant: true, implicitCodeGrant: false },
        scopes: [cognito.OAuthScope.OPENID, cognito.OAuthScope.EMAIL],
        callbackUrls: [`https://${c.domainName}/admin/callback`],
        logoutUrls: [`https://${c.domainName}/admin/`],
      },
      supportedIdentityProviders: [cognito.UserPoolClientIdentityProvider.COGNITO],
      preventUserExistenceErrors: true,
      enableTokenRevocation: true,
      accessTokenValidity: Duration.hours(1),
      idTokenValidity: Duration.hours(1),
      refreshTokenValidity: Duration.hours(12),
    });

    const hmacSecret = (id: string, purpose: string) =>
      new secretsmanager.Secret(this, id, {
        secretName: `/onbusiness/gem-tender-match/${c.envName}/app/${purpose}`,
        description: `OnBusiness Tender Match ${purpose} key`,
        encryptionKey: this.key,
        generateSecretString: {
          passwordLength: 64,
          excludePunctuation: true,
          includeSpace: false,
        },
        removalPolicy: removal,
      });
    this.jobTokenSecret = hmacSecret('JobTokenHmac', 'job-token-hmac');
    this.requestSecret = hmacSecret('RequestHmac', 'request-hmac');

    // DataVolumeB: a new logical ID, because an EBS AvailabilityZone cannot be
    // updated in place. The previous prod volume stays in ap-south-1a under the
    // retain policy. It was never attached.
    this.dataVolume = new ec2.Volume(this, 'DataVolumeB', {
      availabilityZone: c.availabilityZone,
      size: Size.gibibytes(c.dataVolumeGiB),
      volumeType: ec2.EbsDeviceVolumeType.GP3,
      encrypted: true,
      encryptionKey: this.key,
      volumeName: `${APP_NAME}-${c.envName}-data`,
      removalPolicy: c.retainState ? RemovalPolicy.RETAIN : RemovalPolicy.SNAPSHOT,
    });

    new CfnOutput(this, 'BucketName', { value: this.bucket.bucketName });
    new CfnOutput(this, 'RepositoryUri', { value: this.repository.repositoryUri });
    new CfnOutput(this, 'UserPoolId', { value: this.userPool.userPoolId });
    new CfnOutput(this, 'AdminClientId', { value: this.userPoolClient.userPoolClientId });
    new CfnOutput(this, 'CognitoDomain', {
      value: `${c.cognitoDomainPrefix}.auth.${this.region}.amazoncognito.com`,
    });
    new CfnOutput(this, 'DataVolumeId', { value: this.dataVolume.volumeId });
    new CfnOutput(this, 'JobTokenSecretArn', { value: this.jobTokenSecret.secretArn });
    new CfnOutput(this, 'RequestSecretArn', { value: this.requestSecret.secretArn });

    Validations.of(this.bucket).acknowledge({
      id: 'AwsSolutions-S1',
      reason:
        'Server access logs would record mobile client request metadata; the privacy design keeps no request logs for this bucket. Only the instance role and the owner use it.',
    });
    Validations.of(this.userPool).acknowledge({
      id: 'AwsSolutions-COG3',
      reason:
        'Threat protection (advanced security) needs the Plus feature plan; one owner account with required TOTP MFA does not justify the cost.',
    });
    Validations.of(this.userPool).acknowledge({
      id: 'AwsSolutions-COG8',
      reason:
        'The Plus feature plan is not justified for one owner account; required TOTP MFA and a 14 character password policy protect it.',
    });
    if (!c.requireMfa) {
      Validations.of(this.userPool).acknowledge({
        id: 'AwsSolutions-COG2',
        reason: 'Development pool: MFA optional. Production requires TOTP MFA.',
      });
    }
    for (const secret of [this.jobTokenSecret, this.requestSecret]) {
      Validations.of(secret).acknowledge({
        id: 'AwsSolutions-SMG4',
        reason:
          'HMAC keys rotate by a documented owner procedure with a previous-key overlap (JOB_TOKEN_PREVIOUS_HMAC_SECRET_ARN); a Lambda rotator would invalidate active job tokens.',
      });
    }
  }
}
