import Constants from 'expo-constants';

export interface AppConfig {
  appEnv: 'development' | 'preview' | 'production';
  apiUrl: string;
  deepLinkScheme: string;
  apnsEnvironment: 'development' | 'production';
  privacyPolicyUrl: string;
}

const extra = (Constants.expoConfig?.extra ?? {}) as Partial<AppConfig>;

export const config: AppConfig = {
  appEnv: extra.appEnv ?? 'development',
  apiUrl: extra.apiUrl ?? 'http://localhost:8000',
  deepLinkScheme: extra.deepLinkScheme ?? 'onbusinessgem',
  apnsEnvironment: extra.apnsEnvironment ?? 'development',
  privacyPolicyUrl: extra.privacyPolicyUrl ?? 'http://localhost:8000/privacy',
};

export const appVersion: string = Constants.expoConfig?.version ?? '0.0.0';
