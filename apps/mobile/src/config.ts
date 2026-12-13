import Constants from 'expo-constants';
import { Platform } from 'react-native';

export interface AppConfig {
  appEnv: 'development' | 'preview' | 'production';
  apiUrl: string;
  deepLinkScheme: string;
  apnsEnvironment: 'development' | 'production';
  privacyPolicyUrl: string;
  /** False when this build cannot receive push notifications (Android built without Firebase). */
  pushAvailable: boolean;
}

const extra = (Constants.expoConfig?.extra ?? {}) as Partial<AppConfig> & {
  androidPushConfigured?: boolean;
};

export const config: AppConfig = {
  appEnv: extra.appEnv ?? 'development',
  apiUrl: extra.apiUrl ?? 'http://localhost:8000',
  deepLinkScheme: extra.deepLinkScheme ?? 'onbusinessgem',
  apnsEnvironment: extra.apnsEnvironment ?? 'development',
  privacyPolicyUrl: extra.privacyPolicyUrl ?? 'http://localhost:8000/privacy',
  pushAvailable: Platform.OS !== 'android' || extra.androidPushConfigured !== false,
};

export const appVersion: string = Constants.expoConfig?.version ?? '0.0.0';
