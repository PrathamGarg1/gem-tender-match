import type { ConfigContext, ExpoConfig } from 'expo/config';

type AppEnv = 'development' | 'preview' | 'production';

const APP_ENV = (process.env.APP_ENV ?? 'development') as AppEnv;
const VERSION = process.env.APP_VERSION ?? '1.2.0';
const ANDROID_VERSION_CODE = Number(process.env.ANDROID_VERSION_CODE ?? '2026121505');
// Play limits versionCode across all tracks for one package.
const PLAY_VERSION_CODE_LIMIT = 2_100_000_000;
const IOS_BUILD_NUMBER = process.env.IOS_BUILD_NUMBER ?? '1';
const ANDROID_PACKAGE = process.env.ANDROID_APPLICATION_ID ?? 'in.onbusiness.gemtendermatch';
const IOS_BUNDLE_ID = process.env.IOS_BUNDLE_IDENTIFIER ?? 'in.onbusiness.gemtendermatch';
const SCHEME = process.env.MOBILE_DEEP_LINK_SCHEME ?? 'onbusinessgem';
const API_DOMAIN = process.env.API_DOMAIN_NAME ?? '';
const EAS_PROJECT_ID = process.env.EAS_PROJECT_ID ?? '';
const GOOGLE_SERVICES_JSON = process.env.GOOGLE_SERVICES_JSON || undefined;

function apiUrl(): string {
  if (process.env.API_PUBLIC_URL) {
    const url = new URL(process.env.API_PUBLIC_URL);
    if (APP_ENV !== 'development' && url.protocol !== 'https:') {
      throw new Error('Preview and production API_PUBLIC_URL must use HTTPS.');
    }
    if (url.username || url.password || url.search || url.hash || url.pathname !== '/') {
      throw new Error('API_PUBLIC_URL must be a server origin.');
    }
    return url.origin;
  }
  if (APP_ENV !== 'development') {
    throw new Error('API_PUBLIC_URL is required for preview and production builds.');
  }
  return 'http://localhost:8000';
}

if (
  !Number.isInteger(ANDROID_VERSION_CODE) ||
  ANDROID_VERSION_CODE < 1 ||
  ANDROID_VERSION_CODE > PLAY_VERSION_CODE_LIMIT
) {
  throw new Error('ANDROID_VERSION_CODE must be an integer from 1 to 2100000000.');
}

if (!['development', 'preview', 'production'].includes(APP_ENV))
  throw new Error('Invalid APP_ENV.');
const universalLinks = API_DOMAIN !== '';
if (universalLinks && new URL(apiUrl()).hostname !== API_DOMAIN)
  throw new Error('API_DOMAIN_NAME must match the API_PUBLIC_URL host.');
const release = APP_ENV !== 'development';

export default ({ config }: ConfigContext): ExpoConfig => ({
  ...config,
  name:
    APP_ENV === 'production'
      ? ANDROID_PACKAGE === 'in.onbusiness.gemtendermatch.direct'
        ? 'OnBusiness Tenders Direct'
        : 'OnBusiness Tenders'
      : `OnBusiness Tenders (${APP_ENV})`,
  slug: 'onbusiness-gem-tender-match',
  owner: process.env.EAS_OWNER || undefined,
  version: VERSION,
  runtimeVersion: { policy: 'appVersion' },
  scheme: SCHEME,
  orientation: 'default',
  userInterfaceStyle: 'automatic',
  icon: './assets/icon.png',
  web: { favicon: './assets/favicon.png' },
  ios: {
    bundleIdentifier: IOS_BUNDLE_ID,
    buildNumber: IOS_BUILD_NUMBER,
    supportsTablet: true,
    associatedDomains: universalLinks ? [`applinks:${API_DOMAIN}`] : undefined,
    infoPlist: {
      ITSAppUsesNonExemptEncryption: false,
    },
    privacyManifests: {
      NSPrivacyTracking: false,
      NSPrivacyTrackingDomains: [],
      NSPrivacyCollectedDataTypes: [
        {
          NSPrivacyCollectedDataType: 'NSPrivacyCollectedDataTypeDeviceID',
          NSPrivacyCollectedDataTypeLinked: false,
          NSPrivacyCollectedDataTypeTracking: false,
          NSPrivacyCollectedDataTypePurposes: ['NSPrivacyCollectedDataTypePurposeAppFunctionality'],
        },
      ],
      NSPrivacyAccessedAPITypes: [
        {
          NSPrivacyAccessedAPIType: 'NSPrivacyAccessedAPICategoryUserDefaults',
          NSPrivacyAccessedAPITypeReasons: ['CA92.1'],
        },
        {
          NSPrivacyAccessedAPIType: 'NSPrivacyAccessedAPICategoryFileTimestamp',
          NSPrivacyAccessedAPITypeReasons: ['0A2A.1', '3B52.1', 'C617.1'],
        },
        {
          NSPrivacyAccessedAPIType: 'NSPrivacyAccessedAPICategoryDiskSpace',
          NSPrivacyAccessedAPITypeReasons: ['E174.1', '85F4.1'],
        },
        {
          NSPrivacyAccessedAPIType: 'NSPrivacyAccessedAPICategorySystemBootTime',
          NSPrivacyAccessedAPITypeReasons: ['35F9.1'],
        },
      ],
    },
  },
  android: {
    package: ANDROID_PACKAGE,
    googleServicesFile: GOOGLE_SERVICES_JSON,
    versionCode: ANDROID_VERSION_CODE,
    adaptiveIcon: {
      foregroundImage: './assets/adaptive-icon.png',
      monochromeImage: './assets/adaptive-icon-monochrome.png',
      backgroundImage: './assets/adaptive-background.png',
      backgroundColor: '#1D9E55',
    },
    // Let the router consume Back on nested screens before Android backgrounds the task.
    predictiveBackGestureEnabled: false,
    allowBackup: false,
    permissions: ['android.permission.POST_NOTIFICATIONS'],
    blockedPermissions: [
      'com.google.android.gms.permission.AD_ID',
      'android.permission.RECORD_AUDIO',
      'android.permission.READ_EXTERNAL_STORAGE',
      'android.permission.WRITE_EXTERNAL_STORAGE',
      'android.permission.SYSTEM_ALERT_WINDOW',
    ],
    intentFilters: universalLinks
      ? [
          {
            action: 'VIEW',
            autoVerify: true,
            data: [{ scheme: 'https', host: API_DOMAIN, pathPrefix: '/analysis/' }],
            category: ['BROWSABLE', 'DEFAULT'],
          },
        ]
      : undefined,
  },
  plugins: [
    './plugins/withReleaseSigning',
    './plugins/withAndroidPushPrivacy',
    ['./plugins/withIosReleaseInfoPlist', { release }],
    'expo-router',
    // Secure storage never asks for biometrics, so no Face ID usage string.
    ['expo-secure-store', { faceIDPermission: false }],
    [
      'expo-notifications',
      {
        // Preview (ad hoc) and production builds both register with production APNs.
        mode: release ? 'production' : 'development',
        icon: './assets/notification-icon.png',
        largeIcon: './assets/notification-large.png',
        color: '#1D9E55',
        defaultChannel: 'analysis-ready',
        enableBackgroundRemoteNotifications: false,
      },
    ],
    [
      'expo-splash-screen',
      {
        image: './assets/splash.png',
        imageWidth: 240,
        resizeMode: 'contain',
        backgroundColor: '#FFFEF8',
        dark: { image: './assets/splash-dark.png', backgroundColor: '#0D291D' },
      },
    ],
  ],
  experiments: { typedRoutes: false },
  extra: {
    appEnv: APP_ENV,
    androidApplicationId: ANDROID_PACKAGE,
    lifetimePage: process.env.RAZORPAY_LIFETIME_PAGE_URL,
    apiUrl: apiUrl(),
    deepLinkScheme: SCHEME,
    apnsEnvironment: release ? 'production' : 'development',
    // Android push needs Firebase; without google-services.json the device cannot get a token.
    androidPushConfigured: Boolean(GOOGLE_SERVICES_JSON),
    iosPushConfigured: process.env.IOS_PUSH_CONFIGURED === 'true',
    privacyPolicyUrl: process.env.PRIVACY_POLICY_URL ?? `${apiUrl()}/privacy`,
    eas: EAS_PROJECT_ID ? { projectId: EAS_PROJECT_ID } : undefined,
  },
});
