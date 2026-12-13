import { useEffect, useRef } from 'react';
import { Platform } from 'react-native';
import * as Device from 'expo-device';
import * as Notifications from 'expo-notifications';
import { router, useRootNavigationState } from 'expo-router';
import type { Api } from '@onbusiness/api-client';
import { parseJobDeepLink } from '@onbusiness/shared-types';
import { config } from './config';
import {
  clearPushRegistration,
  loadJob,
  loadPushRegistration,
  savePushRegistration,
} from './storage';

Notifications.setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: false,
    shouldSetBadge: false,
  }),
});

const JOB_ID = /^[A-Za-z0-9-]{8,64}$/;

/** The payload carries only job_id and the deep link; never the job token. */
export function jobIdFromNotification(
  data: Record<string, unknown> | undefined | null,
): string | null {
  if (!data) return null;
  const url = typeof data.url === 'string' ? data.url : null;
  if (url) {
    const fromUrl = parseJobDeepLink(url, config.deepLinkScheme);
    if (fromUrl) return fromUrl;
  }
  const id = typeof data.job_id === 'string' ? data.job_id : null;
  return id && JOB_ID.test(id) ? id : null;
}

export function useNotificationRouting(): void {
  const response = Notifications.useLastNotificationResponse();
  const navigationReady = Boolean(useRootNavigationState()?.key);
  const handled = useRef<unknown>(null);
  useEffect(() => {
    if (!navigationReady || !response || handled.current === response) return;
    if (response.actionIdentifier !== Notifications.DEFAULT_ACTION_IDENTIFIER) return;
    handled.current = response;
    const jobId = jobIdFromNotification(response.notification.request.content.data);
    if (!jobId) return;
    // The imperative router only accepts navigation after the root layout's first commit.
    const timer = setTimeout(() => router.push(`/analysis/${encodeURIComponent(jobId)}`), 0);
    return () => clearTimeout(timer);
  }, [navigationReady, response]);
}

export type RegistrationOutcome = 'registered' | 'denied' | 'unsupported' | 'failed';

export const ANDROID_CHANNEL_ID = 'analysis-ready';

function pushPlatform(): 'android' | 'ios' | 'ios_sandbox' | null {
  if (Platform.OS === 'android') return 'android';
  if (Platform.OS === 'ios') return config.apnsEnvironment === 'production' ? 'ios' : 'ios_sandbox';
  return null;
}

/**
 * Ask the server to notify this phone when the job's batch is ready. The server forgets the
 * registration after notifying, so this is called again for each expansion batch.
 * Never throws: notifications are optional and the app keeps polling while open.
 */
export async function registerForJobNotifications(
  api: Api,
  jobId: string,
  jobToken: string,
  { prompt }: { prompt: boolean },
): Promise<RegistrationOutcome> {
  const platform = pushPlatform();
  if (!Device.isDevice || !platform || !config.pushAvailable) return 'unsupported';
  try {
    if (platform === 'android') {
      await Notifications.setNotificationChannelAsync(ANDROID_CHANNEL_ID, {
        name: 'Analysis ready',
        importance: Notifications.AndroidImportance.HIGH,
      });
    }
    let { status } = await Notifications.getPermissionsAsync();
    if (status === 'undetermined' && prompt) {
      ({ status } = await Notifications.requestPermissionsAsync());
    }
    if (status !== 'granted') return 'denied';
    const device = await Notifications.getDevicePushTokenAsync();
    if (typeof device.data !== 'string' || !device.data) return 'unsupported';
    await api.registerNotification(jobId, jobToken, {
      platform,
      native_device_token: device.data,
    });
    const current = await loadPushRegistration();
    const jobIds = [jobId, ...(current?.jobIds ?? []).filter((id) => id !== jobId)].slice(0, 10);
    await savePushRegistration({ jobIds, platform, registeredAt: new Date().toISOString() });
    return 'registered';
  } catch {
    return 'failed';
  }
}

/** Remove every server-side notification registration this phone made, then forget them locally. */
export async function revokeJobNotifications(api: Api): Promise<void> {
  const current = await loadPushRegistration();
  if (!current) return;
  for (const jobId of current.jobIds) {
    const job = await loadJob(jobId);
    if (!job) continue;
    try {
      await api.unregisterNotification(jobId, job.token);
    } catch {
      // Expired or unknown jobs have nothing left to remove; the server also expires targets within 24 hours.
    }
  }
  await clearPushRegistration();
}
