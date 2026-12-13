/**
 * Deployment configuration. Development and production share the same stacks; only these
 * values differ. Everything synth needs is explicit, so `cdk synth` never queries AWS.
 *
 * Owner-specific values (domain, hosted zone) come from CDK context (`-c key=value`) or
 * environment variables, never from cdk.context.json, and none of them are secrets.
 */

export type EnvName = 'dev' | 'prod';

export interface DeploymentConfig {
  envName: EnvName;
  account: string;
  region: 'ap-south-1';
  /** The instance and its retained data volume live in this zone. */
  availabilityZone: string;
  /** The load balancer needs a second zone. */
  secondAvailabilityZone: string;
  vpcCidr: string;
  domainName: string;
  hostedZoneId: string;
  hostedZoneName: string;
  /** Existing ap-south-1 ACM certificate; when absent a DNS-validated one is created. */
  certificateArn?: string;
  instanceType: string;
  dataVolumeGiB: number;
  rootVolumeGiB: number;
  bedrockRegion: 'us-east-1';
  bedrockModelId: string;
  cognitoDomainPrefix: string;
  logRetentionDays: number;
  alarmEmail?: string;
  /** Only when the account has no organization or account CloudTrail. */
  createCloudTrail: boolean;
  dualStack: boolean;
  /** Production keeps stateful resources and enables termination protection. */
  retainState: boolean;
  requireMfa: boolean;
}

export const DEFAULT_ACCOUNT = '439446323592';
export const DEFAULT_MODEL_ID = 'openai.gpt-oss-120b-1:0';
export const APP_NAME = 'onbusiness-gem';
export const CONTAINER_PORT = 8000;
export const DATA_DIR = '/var/lib/onbusiness-gem';

/** SSM parameter and secret names shared with scripts/deploy and the instance. */
export function names(envName: EnvName) {
  const prefix = `/onbusiness/gem-tender-match/${envName}`;
  return {
    prefix,
    imageTagParameter: `${prefix}/image-tag`,
    snsParameters: {
      android: `${prefix}/sns/android-platform-application-arn`,
      iosSandbox: `${prefix}/sns/ios-sandbox-platform-application-arn`,
      ios: `${prefix}/sns/ios-platform-application-arn`,
    },
    /** Names created by scripts/deploy/configure_sns_platform_apps.py. */
    snsApplications: [
      { platform: 'GCM', name: `onbusiness-gem-${envName}-android` },
      { platform: 'APNS_SANDBOX', name: `onbusiness-gem-${envName}-ios-sandbox` },
      { platform: 'APNS', name: `onbusiness-gem-${envName}-ios` },
    ],
    appSettingsParameters: {
      iosTeamId: `${prefix}/app/ios-team-id`,
      androidCertSha256: `${prefix}/app/android-cert-sha256`,
    },
  };
}

type Lookup = (key: string) => string | undefined;

function required(lookup: Lookup, key: string): string {
  const value = lookup(key);
  if (!value) {
    throw new Error(
      `Missing deployment setting "${key}". Pass -c ${key}=... or set ${envVar(key)}.`,
    );
  }
  return value;
}

function envVar(key: string): string {
  return key.replace(/([A-Z])/g, '_$1').toUpperCase();
}

const BASE: Record<
  EnvName,
  Omit<DeploymentConfig, 'domainName' | 'hostedZoneId' | 'hostedZoneName'>
> = {
  dev: {
    envName: 'dev',
    account: DEFAULT_ACCOUNT,
    region: 'ap-south-1',
    availabilityZone: 'ap-south-1a',
    secondAvailabilityZone: 'ap-south-1b',
    vpcCidr: '10.41.0.0/16',
    instanceType: 't4g.medium',
    dataVolumeGiB: 30,
    rootVolumeGiB: 20,
    bedrockRegion: 'us-east-1',
    bedrockModelId: DEFAULT_MODEL_ID,
    cognitoDomainPrefix: 'onbusiness-gem-dev',
    logRetentionDays: 7,
    createCloudTrail: false,
    dualStack: false,
    retainState: false,
    requireMfa: false,
  },
  prod: {
    envName: 'prod',
    account: DEFAULT_ACCOUNT,
    region: 'ap-south-1',
    availabilityZone: 'ap-south-1a',
    secondAvailabilityZone: 'ap-south-1b',
    vpcCidr: '10.40.0.0/16',
    instanceType: 't4g.medium',
    dataVolumeGiB: 30,
    rootVolumeGiB: 20,
    bedrockRegion: 'us-east-1',
    bedrockModelId: DEFAULT_MODEL_ID,
    cognitoDomainPrefix: 'onbusiness-gem',
    logRetentionDays: 30,
    createCloudTrail: false,
    dualStack: false,
    retainState: true,
    requireMfa: true,
  },
};

export function loadConfig(lookup: Lookup): DeploymentConfig {
  const envName = (lookup('envName') ?? 'prod') as EnvName;
  if (!(envName in BASE)) throw new Error(`envName must be dev or prod, not "${envName}"`);
  const base = BASE[envName];
  const flag = (key: string, fallback: boolean) => {
    const value = lookup(key);
    return value === undefined ? fallback : value === 'true';
  };
  const config: DeploymentConfig = {
    ...base,
    account: lookup('account') ?? base.account,
    availabilityZone: lookup('availabilityZone') ?? base.availabilityZone,
    secondAvailabilityZone: lookup('secondAvailabilityZone') ?? base.secondAvailabilityZone,
    domainName: required(lookup, 'domainName'),
    hostedZoneId: required(lookup, 'hostedZoneId'),
    hostedZoneName: required(lookup, 'hostedZoneName'),
    certificateArn: lookup('certificateArn') || undefined,
    instanceType: lookup('instanceType') ?? base.instanceType,
    bedrockModelId: lookup('bedrockModelId') ?? base.bedrockModelId,
    cognitoDomainPrefix: lookup('cognitoDomainPrefix') ?? base.cognitoDomainPrefix,
    alarmEmail: lookup('alarmEmail') || undefined,
    createCloudTrail: flag('createCloudTrail', base.createCloudTrail),
    dualStack: flag('dualStack', base.dualStack),
  };
  validate(config);
  return config;
}

function validate(c: DeploymentConfig): void {
  if (!/^\d{12}$/.test(c.account)) throw new Error('account must be a 12 digit AWS account ID');
  for (const zone of [c.availabilityZone, c.secondAvailabilityZone]) {
    if (!zone.startsWith('ap-south-1')) throw new Error(`${zone} is not in ap-south-1`);
  }
  if (c.availabilityZone === c.secondAvailabilityZone) {
    throw new Error('the load balancer needs two different Availability Zones');
  }
  if (!c.domainName.endsWith(c.hostedZoneName.replace(/\.$/, ''))) {
    throw new Error('domainName must be inside hostedZoneName');
  }
  if (!/^[a-z0-9-]{1,63}$/.test(c.cognitoDomainPrefix)) {
    throw new Error('cognitoDomainPrefix must be lowercase letters, digits and hyphens');
  }
  if (c.certificateArn && !c.certificateArn.startsWith('arn:aws:acm:ap-south-1:')) {
    throw new Error('certificateArn must be an ACM certificate in ap-south-1');
  }
  if (!/^t4g\.|^[a-z0-9]+g[a-z]*\./.test(c.instanceType)) {
    throw new Error('instanceType must be a Graviton (ARM64) type such as t4g.medium');
  }
}
