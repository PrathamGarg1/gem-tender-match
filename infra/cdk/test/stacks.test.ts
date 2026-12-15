import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import * as path from 'node:path';
import { App, Stack, Validations } from 'aws-cdk-lib';
import { Match, Template } from 'aws-cdk-lib/assertions';
import * as s3 from 'aws-cdk-lib/aws-s3';
import { AwsSolutionsChecks } from 'cdk-nag';
import { beforeAll, describe, expect, it } from 'vitest';
import { ApplicationStack } from '../lib/application-stack.js';
import { isBurstable, loadConfig, type DeploymentConfig } from '../lib/config.js';
import { StatefulStack } from '../lib/stateful-stack.js';

const CONTEXT: Record<string, string> = {};

function config(overrides: Record<string, string> = {}): DeploymentConfig {
  const values = { ...CONTEXT, ...overrides };
  return loadConfig((key) => values[key]);
}

function build(c: DeploymentConfig) {
  const app = new App({ outdir: mkdtempSync(path.join(tmpdir(), 'cdk-test-')) });
  Validations.of(app).addPlugins(new AwsSolutionsChecks(app));
  const env = { account: c.account, region: c.region };
  const stateful = new StatefulStack(app, 'Stateful', { env, config: c });
  const application = new ApplicationStack(app, 'App', { env, config: c, stateful });
  const assembly = app.synth();
  return {
    assembly,
    stateful: Template.fromStack(stateful),
    application: Template.fromStack(application),
    statefulStack: stateful,
  };
}

function statements(
  template: Template,
): { Sid?: string; Action: string | string[]; Resource: unknown }[] {
  const policies = template.findResources('AWS::IAM::Policy');
  return Object.values(policies).flatMap(
    (p) =>
      (p as { Properties: { PolicyDocument: { Statement: never[] } } }).Properties.PolicyDocument
        .Statement,
  );
}

const asList = (v: string | string[]) => (Array.isArray(v) ? v : [v]);

describe('production', () => {
  let t: ReturnType<typeof build>;
  beforeAll(() => {
    t = build(config({ envName: 'prod' }));
  }, 120_000);

  it('synthesizes offline with no context lookups and passes cdk-nag', () => {
    expect(t.assembly.manifest.missing ?? []).toEqual([]);
    for (const artifact of t.assembly.stacks) {
      expect(artifact.messages.filter((m) => m.level === 'error')).toEqual([]);
    }
  });

  it('keeps stateful resources and protects the stack', () => {
    expect(t.statefulStack.terminationProtection).toBe(true);
    t.stateful.hasResourceProperties('AWS::KMS::Key', { EnableKeyRotation: true });
    for (const type of [
      'AWS::KMS::Key',
      'AWS::S3::Bucket',
      'AWS::ECR::Repository',
      'AWS::EC2::Volume',
      'AWS::Cognito::UserPool',
    ]) {
      t.stateful.hasResource(type, { DeletionPolicy: 'Retain', UpdateReplacePolicy: 'Retain' });
    }
  });

  it('creates a private, versioned, KMS-encrypted bucket with lifecycle rules', () => {
    t.stateful.hasResourceProperties('AWS::S3::Bucket', {
      VersioningConfiguration: { Status: 'Enabled' },
      PublicAccessBlockConfiguration: {
        BlockPublicAcls: true,
        BlockPublicPolicy: true,
        IgnorePublicAcls: true,
        RestrictPublicBuckets: true,
      },
      BucketEncryption: {
        ServerSideEncryptionConfiguration: [
          Match.objectLike({
            ServerSideEncryptionByDefault: Match.objectLike({ SSEAlgorithm: 'aws:kms' }),
          }),
        ],
      },
      LifecycleConfiguration: {
        Rules: Match.arrayWith([
          Match.objectLike({
            Prefix: 'sqlite-backups/',
            NoncurrentVersionExpiration: { NoncurrentDays: 30 },
          }),
          Match.objectLike({ Prefix: 'diagnostics/redacted/', ExpirationInDays: 14 }),
        ]),
      },
    });
  });

  it('scans images on push and keeps the latest ten', () => {
    t.stateful.hasResourceProperties('AWS::ECR::Repository', {
      ImageScanningConfiguration: { ScanOnPush: true },
      ImageTagMutability: 'IMMUTABLE',
      LifecyclePolicy: { LifecyclePolicyText: Match.stringLikeRegexp('"countNumber":10') },
    });
  });

  it('protects the admin pool with required TOTP MFA and a PKCE public client', () => {
    t.stateful.hasResourceProperties('AWS::Cognito::UserPool', {
      AdminCreateUserConfig: { AllowAdminCreateUserOnly: true },
      MfaConfiguration: 'ON',
      EnabledMfas: ['SOFTWARE_TOKEN_MFA'],
    });
    t.stateful.hasResourceProperties('AWS::Cognito::UserPoolGroup', { GroupName: 'admins' });
    t.stateful.hasResourceProperties('AWS::Cognito::UserPoolClient', {
      GenerateSecret: false,
      AllowedOAuthFlows: ['code'],
      AllowedOAuthFlowsUserPoolClient: true,
      AllowedOAuthScopes: ['openid', 'email'],
      CallbackURLs: ['https://api.mobile.onbusiness.in/admin/callback'],
      LogoutURLs: ['https://api.mobile.onbusiness.in/admin/'],
      EnableTokenRevocation: true,
      PreventUserExistenceErrors: 'ENABLED',
    });
    expect(t.stateful.findResources('AWS::Cognito::IdentityPool')).toEqual({});
  });

  it('creates the encrypted 30 GB gp3 data volume in the configured zone', () => {
    t.stateful.hasResourceProperties('AWS::EC2::Volume', {
      AvailabilityZone: 'ap-south-1b',
      Size: 30,
      VolumeType: 'gp3',
      Encrypted: true,
    });
  });

  it('lets the instance attach the data volume itself, so replacing the instance works', () => {
    // A CloudFormation attachment would be replaced before the old instance lets go.
    t.application.resourceCountIs('AWS::EC2::VolumeAttachment', 0);
    const statements = Object.values(t.application.findResources('AWS::IAM::Policy')).flatMap(
      (p) =>
        (
          p as {
            Properties: { PolicyDocument: { Statement: Record<string, unknown>[] } };
          }
        ).Properties.PolicyDocument.Statement,
    );
    const attach = statements.filter((s) => s.Action === 'ec2:AttachVolume');
    expect(attach.map((s) => s.Sid).sort()).toEqual([
      'AttachDataVolume',
      'AttachToThisStacksInstance',
    ]);
    const volume = JSON.stringify(attach.find((s) => s.Sid === 'AttachDataVolume')?.Resource);
    expect(volume).toMatch(/:volume\//);
    expect(volume).not.toContain('volume/*');
    expect(attach.find((s) => s.Sid === 'AttachToThisStacksInstance')?.Condition).toEqual({
      StringEquals: {
        'aws:ResourceTag/aws:cloudformation:stack-name': 'App',
      },
    });
    const userData = JSON.stringify(t.application.findResources('AWS::EC2::Instance'));
    expect(userData).toContain('DATA_VOLUME_ID=');
  });

  it('never puts push-provider credentials in the stacks', () => {
    const all = JSON.stringify([t.stateful.toJSON(), t.application.toJSON()]);
    expect(all).not.toMatch(/push\/(fcm|apns)/);
    expect(all).not.toMatch(/PlatformCredential|BEGIN PRIVATE KEY/);
    t.application.hasResourceProperties('AWS::SSM::Parameter', {
      Name: '/onbusiness/gem-tender-match/prod/image-tag',
    });
  });

  it('uses public subnets in two zones with no NAT gateway', () => {
    t.application.resourceCountIs('AWS::EC2::NatGateway', 0);
    t.application.resourceCountIs('AWS::EC2::Subnet', 2);
    t.application.hasResourceProperties('AWS::EC2::Subnet', { AvailabilityZone: 'ap-south-1b' });
    t.application.hasResourceProperties('AWS::EC2::Subnet', { AvailabilityZone: 'ap-south-1c' });
  });

  it('runs one Graviton instance with IMDSv2, no key pair, no SSH and a stable Elastic IP', () => {
    t.application.resourceCountIs('AWS::EC2::Instance', 1);
    t.application.hasResourceProperties('AWS::EC2::Instance', {
      InstanceType: 'c7g.xlarge',
      AvailabilityZone: 'ap-south-1b',
      KeyName: Match.absent(),
      ImageId: { Ref: Match.stringLikeRegexp('al2023.*arm64') },
    });
    t.application.hasResourceProperties('AWS::EC2::Instance', {
      MetadataOptions: {
        HttpEndpoint: 'enabled',
        HttpTokens: 'required',
        HttpPutResponseHopLimit: 1,
      },
    });
    t.application.resourceCountIs('AWS::EC2::EIP', 1);
    t.application.resourceCountIs('AWS::EC2::EIPAssociation', 1);
    const ingress = JSON.stringify(t.application.findResources('AWS::EC2::SecurityGroup'));
    expect(ingress).not.toMatch(/"FromPort":22/);
    t.application.hasResourceProperties('AWS::EC2::SecurityGroupIngress', {
      FromPort: 8000,
      ToPort: 8000,
      SourceSecurityGroupId: Match.anyValue(),
    });
    const sgs = t.application.findResources('AWS::EC2::SecurityGroup');
    const instanceSg = Object.values(sgs).find((sg) =>
      JSON.stringify(sg).includes('Application instance'),
    ) as { Properties: { SecurityGroupIngress?: unknown[] } };
    expect(instanceSg.Properties.SecurityGroupIngress ?? []).toEqual([]);
  });

  it('serves HTTPS on an ALB with redirect, long idle timeout and the live health check', () => {
    t.application.hasResourceProperties('AWS::ElasticLoadBalancingV2::Listener', {
      Port: 443,
      Protocol: 'HTTPS',
    });
    t.application.hasResourceProperties('AWS::ElasticLoadBalancingV2::Listener', {
      Port: 80,
      DefaultActions: [
        Match.objectLike({
          Type: 'redirect',
          RedirectConfig: Match.objectLike({ Protocol: 'HTTPS', Port: '443' }),
        }),
      ],
    });
    t.application.hasResourceProperties('AWS::ElasticLoadBalancingV2::LoadBalancer', {
      Scheme: 'internet-facing',
      LoadBalancerAttributes: Match.arrayWith([
        { Key: 'deletion_protection.enabled', Value: 'true' },
        { Key: 'idle_timeout.timeout_seconds', Value: '150' },
        { Key: 'routing.http.drop_invalid_header_fields.enabled', Value: 'true' },
      ]),
    });
    t.application.hasResourceProperties('AWS::ElasticLoadBalancingV2::TargetGroup', {
      Port: 8000,
      HealthCheckPath: '/v1/health/live',
      TargetGroupAttributes: Match.arrayWith([
        { Key: 'deregistration_delay.timeout_seconds', Value: '30' },
      ]),
    });
    t.application.hasResourceProperties('AWS::CertificateManager::Certificate', {
      DomainName: 'api.mobile.onbusiness.in',
      ValidationMethod: 'DNS',
    });
    t.application.hasResourceProperties('AWS::Route53::RecordSet', {
      Name: 'api.mobile.onbusiness.in.',
      Type: 'A',
    });
    expect(
      Object.values(t.application.findResources('AWS::Route53::RecordSet')).some((r) =>
        JSON.stringify(r).includes('"Type":"AAAA"'),
      ),
    ).toBe(false);
  });

  it('scopes the instance role precisely', () => {
    const all = statements(t.application);
    const actions = all.flatMap((s) => asList(s.Action));
    for (const forbidden of [
      '*',
      'bedrock:*',
      's3:*',
      'sns:*',
      'kms:*',
      'secretsmanager:*',
      'iam:PassRole',
    ]) {
      expect(actions).not.toContain(forbidden);
    }
    const bedrock = all.find((s) => asList(s.Action).includes('bedrock:InvokeModel'));
    expect(bedrock?.Resource).toBe(
      'arn:aws:bedrock:us-east-1::foundation-model/openai.gpt-oss-120b-1:0',
    );
    const create = all.find((s) => asList(s.Action).includes('sns:CreatePlatformEndpoint'));
    expect(JSON.stringify(create?.Resource)).toContain('app/GCM/onbusiness-gem-prod-android');
    expect(JSON.stringify(create?.Resource)).toContain(
      'app/APNS_SANDBOX/onbusiness-gem-prod-ios-sandbox',
    );
    expect(JSON.stringify(create?.Resource)).toContain('app/APNS/onbusiness-gem-prod-ios');
    const maintenance = all.find((s) => s.Sid === 'PushAndroidEndpointMaintenance');
    expect(maintenance?.Action).toEqual([
      'sns:DeleteEndpoint',
      'sns:GetEndpointAttributes',
      'sns:Publish',
      'sns:SetEndpointAttributes',
    ]);
    expect(maintenance?.Resource).toMatch(
      /^arn:aws:sns:ap-south-1:\d+:app\/GCM\/onbusiness-gem-prod-android$/,
    );
    const publish = all.find((s) => asList(s.Action).includes('sns:Publish'));
    expect(JSON.stringify(publish?.Resource)).toContain(
      'endpoint/GCM/onbusiness-gem-prod-android/*',
    );
    expect(JSON.stringify(publish?.Resource)).not.toContain('"*"');
    const objects = all.find((s) => asList(s.Action).includes('s3:PutObject'));
    const objectArns = JSON.stringify(objects?.Resource);
    for (const prefix of [
      'extracted-text/*',
      'search-index/*',
      'sqlite-backups/*',
      'diagnostics/redacted/*',
    ]) {
      expect(objectArns).toContain(prefix);
    }
    const secrets = all.filter((s) =>
      asList(s.Action).some((a) => a.startsWith('secretsmanager:')),
    );
    expect(secrets).toHaveLength(1);
    expect(JSON.stringify(t.application.toJSON())).not.toContain('AdministratorAccess');
  });

  it('lets the instance read only the named tuning parameters', () => {
    const statements = Object.values(t.application.findResources('AWS::IAM::Policy')).flatMap(
      (p) =>
        (
          p as {
            Properties: {
              PolicyDocument: { Statement: { Sid?: string; Action: unknown; Resource: unknown }[] };
            };
          }
        ).Properties.PolicyDocument.Statement,
    );
    const tuning = statements.find((s) => s.Sid === 'TuningParameters');
    expect(tuning?.Action).toBe('ssm:GetParameters');
    const resources = JSON.stringify(tuning?.Resource);
    expect(resources).toContain(
      'parameter/onbusiness/gem-tender-match/prod/tuning/gem-list-concurrency',
    );
    expect(resources).toContain(
      'parameter/onbusiness/gem-tender-match/prod/tuning/max-candidates-per-job',
    );
    expect(resources).not.toContain('*');
  });

  it('sets short log retention and the required alarms', () => {
    t.application.allResourcesProperties('AWS::Logs::LogGroup', {
      RetentionInDays: Match.anyValue(),
    });
    const names = Object.values(t.application.findResources('AWS::CloudWatch::Alarm')).map(
      (a) => (a as { Properties: { AlarmName: string } }).Properties.AlarmName,
    );
    expect(names.sort()).toEqual(
      [
        'backup-restore-test',
        'data-disk-space',
        'instance-status-check',
        'memory',
        'oldest-queued-read',
        'target-5xx',
        'tender-read-failures',
      ].map((n) => `onbusiness-gem-prod-${n}`),
    );
    t.application.hasResourceProperties('AWS::CloudWatch::Alarm', {
      AlarmName: 'onbusiness-gem-prod-backup-restore-test',
      MetricName: 'BackupRestoreTestSucceeded',
      TreatMissingData: 'breaching',
      Period: 3600,
      EvaluationPeriods: 24,
      DatapointsToAlarm: 24,
    });
    for (const alarm of Object.values(t.application.findResources('AWS::CloudWatch::Alarm'))) {
      const p = (alarm as { Properties: { Period: number; EvaluationPeriods: number } }).Properties;
      expect(p.Period * p.EvaluationPeriods).toBeLessThanOrEqual(86_400);
    }
  });

  it('has no scheduler, CloudTrail by default, or em dashes in names and descriptions', () => {
    for (const template of [t.stateful, t.application]) {
      template.resourceCountIs('AWS::Events::Rule', 0);
      template.resourceCountIs('AWS::Scheduler::Schedule', 0);
      template.resourceCountIs('AWS::CloudTrail::Trail', 0);
      expect(JSON.stringify(template.toJSON())).not.toMatch(/\u2014|\u2013/);
    }
  });
});

describe('development', () => {
  it('shares the stacks but allows teardown and optional MFA', () => {
    const t = build(config({ envName: 'dev' }));
    expect(t.statefulStack.terminationProtection).toBe(false);
    t.stateful.hasResource('AWS::S3::Bucket', { DeletionPolicy: 'Delete' });
    t.stateful.hasResourceProperties('AWS::Cognito::UserPool', { MfaConfiguration: 'OPTIONAL' });
    t.application.hasResourceProperties('AWS::EC2::Instance', { InstanceType: 't4g.medium' });
    t.application.hasResourceProperties('AWS::CloudWatch::Alarm', {
      AlarmName: 'onbusiness-gem-dev-cpu-credit-balance',
      MetricName: 'CPUCreditBalance',
    });
    t.application.hasResourceProperties('AWS::CloudWatch::Alarm', {
      AlarmName: 'onbusiness-gem-dev-cpu-surplus-charges',
    });
  }, 120_000);
});

describe('instance type override', () => {
  it('adds the CPU credit alarms only for burstable types such as the t4g.xlarge fallback', () => {
    const t = build(config({ instanceType: 't4g.xlarge' }));
    t.application.hasResourceProperties('AWS::EC2::Instance', { InstanceType: 't4g.xlarge' });
    const names = Object.values(t.application.findResources('AWS::CloudWatch::Alarm')).map(
      (a) => (a as { Properties: { AlarmName: string } }).Properties.AlarmName,
    );
    expect(names).toContain('onbusiness-gem-prod-cpu-credit-balance');
    expect(names).toContain('onbusiness-gem-prod-cpu-surplus-charges');
    expect(isBurstable('c7g.xlarge')).toBe(false);
    expect(isBurstable('t4g.large')).toBe(true);
  }, 120_000);
});

describe('configuration', () => {
  it('rejects unsafe or incomplete settings before synth', () => {
    expect(() => config({ hostedZoneId: 'not-a-zone' })).toThrow(/hostedZoneId/);
    expect(() => config({ availabilityZone: 'us-east-1a' })).toThrow(/not in ap-south-1/);
    expect(() => config({ instanceType: 't3.medium' })).toThrow(/Graviton/);
    expect(() => config({ domainName: 'api.other.in' })).toThrow(/inside hostedZoneName/);
    expect(() => config({ certificateArn: 'arn:aws:acm:us-east-1:1:certificate/x' })).toThrow(
      /ap-south-1/,
    );
  });

  it('defaults to the mobile.onbusiness.in zone: api for prod, api-dev for dev', () => {
    expect(config()).toMatchObject({
      domainName: 'api.mobile.onbusiness.in',
      hostedZoneName: 'mobile.onbusiness.in',
      hostedZoneId: 'Z10186111GMKA8FBDSBOM',
    });
    expect(config({ envName: 'dev' }).domainName).toBe('api-dev.mobile.onbusiness.in');
    expect(config({ domainName: 'api.example.in', hostedZoneName: 'example.in' }).domainName).toBe(
      'api.example.in',
    );
  });

  it('uses an imported certificate and dual stack only when configured', () => {
    const t = build(
      config({
        certificateArn: 'arn:aws:acm:ap-south-1:439446323592:certificate/abc',
        dualStack: 'true',
        createCloudTrail: 'true',
      }),
    );
    t.application.resourceCountIs('AWS::CertificateManager::Certificate', 0);
    t.application.hasResourceProperties('AWS::Route53::RecordSet', { Type: 'AAAA' });
    t.application.resourceCountIs('AWS::CloudTrail::Trail', 1);
  }, 120_000);

  it('fails synth when a resource violates the AwsSolutions pack', () => {
    const app = new App({ outdir: mkdtempSync(path.join(tmpdir(), 'cdk-nag-')) });
    Validations.of(app).addPlugins(new AwsSolutionsChecks(app));
    const stack = new Stack(app, 'Bad', { env: { account: '439446323592', region: 'ap-south-1' } });
    new s3.Bucket(stack, 'Open');
    expect(() => app.synth()).toThrow();
  });
});
