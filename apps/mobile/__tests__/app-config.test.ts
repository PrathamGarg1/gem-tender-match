import type { ConfigContext, ExpoConfig } from 'expo/config';

function buildConfig(overrides: Record<string, string>) {
  const env = {
    ...process.env,
    APP_ENV: 'production',
    API_PUBLIC_URL: 'https://example.test',
    API_DOMAIN_NAME: 'example.test',
    ANDROID_APPLICATION_ID: 'in.onbusiness.gemtendermatch',
    ANDROID_VERSION_CODE: '2026121502',
    MOBILE_DEEP_LINK_SCHEME: 'onbusinessgem',
    GOOGLE_SERVICES_JSON: '',
    ...overrides,
  };
  const original = jest.replaceProperty(process, 'env', env);
  try {
    let config: ExpoConfig | undefined;
    jest.isolateModules(() => {
      const expo = require('../app.config') as typeof import('../app.config');
      config = expo.default({ config: {} } as ConfigContext);
    });
    return config;
  } finally {
    original.restore();
  }
}

it.each(['1', '2026121502', '2026121503', '2026121504', '2100000000'])(
  'preserves valid Android version code %s without rounding',
  (code) => {
    expect(buildConfig({ ANDROID_VERSION_CODE: code })?.android?.versionCode).toBe(Number(code));
  },
);

it.each([
  ['OnBusiness Tenders', 'in.onbusiness.gemtendermatch', 'onbusinessgem'],
  ['OnBusiness Tenders Direct', 'in.onbusiness.gemtendermatch.direct', 'onbusinessgemdirect'],
])('keeps the correct package and verified analysis links for %s', (name, appId, scheme) => {
  const app = buildConfig({ ANDROID_APPLICATION_ID: appId, MOBILE_DEEP_LINK_SCHEME: scheme });
  expect(app).toMatchObject({
    name,
    scheme,
    android: {
      package: appId,
      predictiveBackGestureEnabled: false,
      allowBackup: false,
      intentFilters: [
        {
          autoVerify: true,
          data: [{ scheme: 'https', host: 'example.test', pathPrefix: '/analysis/' }],
        },
      ],
    },
    extra: { androidPushConfigured: false, apiUrl: 'https://example.test' },
  });
});

it('blocks a production build with an insecure API origin or mismatched app links', () => {
  expect(() => buildConfig({ API_PUBLIC_URL: 'http://example.test' })).toThrow(/HTTPS/);
  expect(() => buildConfig({ API_DOMAIN_NAME: 'other.test' })).toThrow(/API_DOMAIN_NAME/);
});

it.each(['', '0', '-1', '1.5', 'abc', '2100000001'])(
  'rejects invalid Android version code %s before building',
  (code) => {
    expect(() => buildConfig({ ANDROID_VERSION_CODE: code })).toThrow(/ANDROID_VERSION_CODE/);
  },
);

it('ships the parakeet launcher and the separate OnBusiness switch for push alerts', () => {
  const config = buildConfig({});
  expect(config?.icon).toBe('./assets/icon.png');
  expect(config?.android?.adaptiveIcon).toMatchObject({
    foregroundImage: './assets/adaptive-icon.png',
    backgroundImage: './assets/adaptive-background.png',
    monochromeImage: './assets/adaptive-icon-monochrome.png',
  });
  expect(config?.plugins).toContainEqual([
    'expo-notifications',
    expect.objectContaining({
      icon: './assets/notification-icon.png',
      largeIcon: './assets/notification-large.png',
      color: '#1D9E55',
      defaultChannel: 'analysis-ready',
    }),
  ]);
});
