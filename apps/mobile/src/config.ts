import { checkoutPage } from './offer';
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
  lifetimePage?: string | null;
}

const extra = (Constants.expoConfig?.extra ?? {}) as Partial<AppConfig> & {
  androidApplicationId?: string;
  androidPushConfigured?: boolean;
  iosPushConfigured?: boolean;
};

// Web and its API share an origin in both the local preview and production.
const previewOrigin =
  Platform.OS === 'web' && typeof window !== 'undefined' ? window.location.origin : null;
export const config: AppConfig = {
  appEnv: extra.appEnv ?? 'development',
  apiUrl: previewOrigin ?? extra.apiUrl ?? 'http://localhost:8000',
  deepLinkScheme: extra.deepLinkScheme ?? 'onbusinessgem',
  apnsEnvironment: extra.apnsEnvironment ?? 'development',
  privacyPolicyUrl: previewOrigin
    ? previewOrigin + '/privacy'
    : (extra.privacyPolicyUrl ?? 'http://localhost:8000/privacy'),
  lifetimePage: checkoutPage(
    Platform.OS,
    extra.androidApplicationId,
    extra.lifetimePage ?? undefined,
  ),
  pushAvailable:
    (Platform.OS === 'android' && extra.androidPushConfigured === true) ||
    (Platform.OS === 'ios' && extra.iosPushConfigured === true),
};

export const appVersion: string = Constants.expoConfig?.version ?? '0.0.0';
