import { useEffect, useRef } from 'react';
import { AppState, Platform } from 'react-native';
import * as Device from 'expo-device';
import * as Notifications from 'expo-notifications';
import { router, usePathname, useRootNavigationState } from 'expo-router';
import { ApiClientError, type Api } from '@onbusiness/api-client';
import { parseJobDeepLink } from '@onbusiness/shared-types';
import { config } from './config';
import {
  listJobs,
  loadJob,
  loadPushPreference,
  loadPushRegistration,
  savePushPreference,
  savePushRegistration,
  updateJob,
  type StoredJob,
} from './storage';

let visiblePath: string | null = null;

export function notificationPresentation(
  data: Record<string, unknown> | undefined,
  path: string | null,
  appState: typeof AppState.currentState,
): Notifications.NotificationBehavior {
  // Successive batches can finish while the seller is already comparing this job.
  const id = jobIdFromNotification(data);
  const quiet = appState === 'active' && id !== null && path === '/analysis/' + id;
  return {
    shouldShowBanner: !quiet,
    shouldShowList: true,
    shouldPlaySound: !quiet,
    shouldSetBadge: false,
  };
}

Notifications.setNotificationHandler({
  handleNotification: async ({ request }) =>
    notificationPresentation(request.content.data, visiblePath, AppState.currentState),
});

const JOB_ID = /^[A-Za-z0-9-]{8,64}$/;

/** The payload carries only job_id and the deep link; never the job token. */
export function jobIdFromNotification(
  data: Record<string, unknown> | undefined | null,
): string | null {
  if (!data) return null;
  const id = typeof data.job_id === 'string' ? data.job_id : null;
  const url = typeof data.url === 'string' ? data.url : null;
  if (url) {
    const fromUrl = parseJobDeepLink(url, config.deepLinkScheme);
    if (fromUrl && id && id !== fromUrl) return null;
    if (fromUrl && JOB_ID.test(fromUrl)) return fromUrl;
  }
  // Direct and Play share FCM. Only use the validated local ID when schemes differ.
  return id && JOB_ID.test(id) ? id : null;
}

export function useNotificationRouting(): void {
  const response = Notifications.useLastNotificationResponse();
  const navigationReady = Boolean(useRootNavigationState()?.key);
  const pathname = usePathname();
  const handled = useRef<unknown>(null);
  useEffect(() => {
    visiblePath = pathname;
    return () => {
      visiblePath = null;
    };
  }, [pathname]);
  useEffect(() => {
    if (!navigationReady || !response || handled.current === response) return;
    if (response.actionIdentifier !== Notifications.DEFAULT_ACTION_IDENTIFIER) return;
    const jobId = jobIdFromNotification(response.notification.request.content.data);
    if (!jobId) return;
    // The imperative router only accepts navigation after the root layout's first commit.
    const timer = setTimeout(() => {
      handled.current = response;
      router.navigate(`/analysis/${encodeURIComponent(jobId)}`);
      Notifications.clearLastNotificationResponse();
    }, 0);
    return () => clearTimeout(timer);
  }, [navigationReady, response]);
}

export type RegistrationOutcome = 'registered' | 'denied' | 'unsupported' | 'failed';

export const ANDROID_CHANNEL_ID = 'analysis-ready';

function pushPlatform(): 'android' | 'ios' | 'ios_sandbox' | null {
  if (!config.pushAvailable) return null;
  // Android emulators with current Google Play Services can receive real FCM pushes.
  if (Platform.OS === 'android') return 'android';
  if (Platform.OS === 'ios' && Device.isDevice)
    return config.apnsEnvironment === 'production' ? 'ios' : 'ios_sandbox';
  return null;
}

export type PushState =
  'unavailable' | 'undetermined' | 'denied' | 'off' | 'ready' | 'pending' | 'registered' | 'failed';
const listeners = new Set<(failedId?: string) => void>();
export function onPushStateChange(listener: (failedId?: string) => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
function changed(failedId?: string) {
  for (const listener of listeners) listener(failedId);
}

function isCurrent(job: StoredJob) {
  return (
    !job.awaitingPreferences &&
    job.notificationStatus !== 'finished' &&
    (!job.expiresAt || Date.parse(job.expiresAt) > Date.now())
  );
}

async function permission(prompt: boolean) {
  if (Platform.OS === 'android') {
    const channel = await Notifications.setNotificationChannelAsync(ANDROID_CHANNEL_ID, {
      name: 'Tender checks',
      description: 'When your tender documents have been checked and are ready to compare.',
      importance: Notifications.AndroidImportance.HIGH,
      sound: 'default',
    });
    if (channel?.importance === Notifications.AndroidImportance.NONE) return 'denied';
  }
  const current = await Notifications.getPermissionsAsync();
  // On a fresh Android 13+ install, notifications are disabled until the first
  // system prompt. Expo can report "denied" with canAskAgain=true in that state.
  const mayRequest =
    current.status === 'undetermined' ||
    (Platform.OS === 'android' &&
      Number(Platform.Version) >= 33 &&
      current.status === 'denied' &&
      current.canAskAgain === true);
  if (!mayRequest) return current.status;
  if (!prompt) return 'undetermined';
  const result = await Notifications.requestPermissionsAsync();
  // A declined prompt must not be repeated automatically on the next shortlist.
  if (Platform.OS === 'android' && result.status === 'denied') await savePushPreference(false);
  return result.status;
}

export async function readPushState(): Promise<PushState> {
  if (!pushPlatform()) return 'unavailable';
  // A second refusal can leave both the saved switch off and Android unable to
  // prompt. Show the system settings route until Android allows the channel.
  const status = await permission(false);
  if (status === 'denied') return 'denied';
  const preference = await loadPushPreference();
  if (preference === false) return 'off';
  if (status !== 'granted') return 'undetermined';
  const jobs = (await listJobs()).filter((j) => isCurrent(j) && !j.notificationsDisabled);
  if (jobs.some((j) => j.notificationStatus === 'failed')) return 'failed';
  if (jobs.some((j) => j.notificationStatus === 'pending')) return 'pending';
  if (jobs.some((j) => j.notificationStatus === 'registered')) return 'registered';
  return preference === true ? 'ready' : 'undetermined';
}

// Finish any pending PUT before the user's DELETE. Permission dialogs never block revocation.
let pendingPush = Promise.resolve();
function queuePush<T>(operation: () => Promise<T>): Promise<T> {
  const task = pendingPush.then(operation);
  pendingPush = task.then(
    () => undefined,
    () => undefined,
  );
  return task;
}

// Token acquisition also emits a token-change event on Android. An event handler must
// use the supplied token directly, otherwise it creates a getToken -> event loop.
let fetchingToken: Promise<string> | undefined;
async function acquireToken() {
  // Google Play Services can still be starting after a clean install. Retry the
  // token read once, never the permission dialog, analysis, or delivery call.
  for (let attempt = 0; ; attempt++) {
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
      const timeout = new Promise<never>((_, reject) => {
        timer = setTimeout(() => reject(new Error('Device token timed out')), 15000);
      });
      const { data } = await Promise.race([Notifications.getDevicePushTokenAsync(), timeout]);
      if (typeof data !== 'string' || !data) throw new Error('No native push token');
      return data;
    } catch (error) {
      if (
        Platform.OS !== 'android' ||
        attempt > 0 ||
        !(error instanceof Error) ||
        !/SERVICE_NOT_AVAILABLE|INTERNAL_SERVER_ERROR|Device token timed out/i.test(error.message)
      )
        throw error;
    } finally {
      clearTimeout(timer);
    }
    await new Promise<void>((resolve) => setTimeout(resolve, 1200));
  }
}
function nativeToken() {
  if (!fetchingToken)
    fetchingToken = acquireToken().finally(() => {
      fetchingToken = undefined;
    });
  return fetchingToken;
}

async function register(
  api: Api,
  jobId: string,
  jobToken: string,
  prompt: boolean,
  refreshedToken?: string,
): Promise<RegistrationOutcome> {
  const platform = pushPlatform();
  if (!platform) return 'unsupported';
  let failedId: string | undefined;
  const allowed = async () => {
    const stored = await loadJob(jobId);
    return (
      stored?.token === jobToken &&
      isCurrent(stored) &&
      !stored.notificationsDisabled &&
      (await loadPushPreference()) !== false
    );
  };
  try {
    if (!(await allowed())) return 'denied';
    await updateJob(jobId, jobToken, { notificationStatus: 'pending' });
    changed();
    const status = await permission(prompt);
    // Android 12 and below may report permission granted before the user has chosen.
    if (
      status !== 'granted' ||
      (platform === 'android' &&
        Number(Platform.Version) < 33 &&
        (await loadPushPreference()) !== true)
    ) {
      await updateJob(jobId, jobToken, { notificationStatus: 'denied' });
      return 'denied';
    }
    if (!(await allowed())) return 'denied';
    const token = refreshedToken ?? (await nativeToken());
    return await queuePush<RegistrationOutcome>(async () => {
      // A revoke or local deletion during the OS dialog must win.
      if (!(await allowed())) return 'denied';
      await savePushPreference(true);
      const current = await loadPushRegistration();
      const jobIds = [jobId, ...(current?.jobIds ?? []).filter((id) => id !== jobId)];
      // Record a revocable attempt before the PUT. A timeout does not prove the PUT failed.
      await savePushRegistration({ jobIds, platform, registeredAt: new Date().toISOString() });
      const result = await api.registerNotification(jobId, jobToken, {
        platform,
        native_device_token: token,
      });
      if (!result.registered) throw new Error('Notification registration was not accepted');
      await updateJob(jobId, jobToken, { notificationStatus: 'registered' });
      return 'registered';
    });
  } catch {
    try {
      if (await allowed()) {
        failedId = jobId;
        await updateJob(jobId, jobToken, { notificationStatus: 'failed' });
      }
    } catch {
      // An unavailable keychain must not interrupt the analysis.
    }
    return 'failed';
  } finally {
    changed(failedId);
  }
}

/** One submission per job at a time, including during a system permission dialog. */
const registering = new Map<string, Promise<RegistrationOutcome>>();
export function registerForJobNotifications(
  api: Api,
  jobId: string,
  jobToken: string,
  { prompt, refreshedToken }: { prompt: boolean; refreshedToken?: string },
): Promise<RegistrationOutcome> {
  const pending = registering.get(jobId);
  if (pending) return pending;
  const request = register(api, jobId, jobToken, prompt, refreshedToken).finally(() =>
    registering.delete(jobId),
  );
  registering.set(jobId, request);
  return request;
}

async function reconnect(api: Api, reason: 'resume' | 'enable' | 'rotate', token?: string) {
  if (!pushPlatform() || (await loadPushPreference()) === false) return;
  const jobs = (await listJobs()).filter(isCurrent);
  for (const job of jobs) {
    if (registering.has(job.jobId)) continue;
    if (job.notificationsDisabled && (reason !== 'enable' || !job.notificationStatus)) continue;
    if (
      reason === 'resume' &&
      !['failed', 'pending', 'denied'].includes(job.notificationStatus ?? '')
    )
      continue;
    if (reason === 'rotate' && job.notificationStatus !== 'registered') continue;
    if (reason !== 'resume') {
      // No registration for past results on a rotated token or when enabling in Settings.
      try {
        const state = await api.job(job.jobId, job.token);
        if (
          state.status !== 'processing' &&
          !(reason === 'enable' && job.notificationStatus === 'failed')
        )
          continue;
        if (state.status === 'complete') continue;
      } catch (error) {
        if (error instanceof ApiClientError && [404, 410].includes(error.status)) continue;
        throw error;
      }
      if (reason === 'enable')
        await updateJob(job.jobId, job.token, { notificationsDisabled: false });
    }
    await registerForJobNotifications(api, job.jobId, job.token, {
      prompt: false,
      refreshedToken: token,
    });
  }
}

export async function enableNotifications(api: Api): Promise<PushState> {
  if (!pushPlatform()) return 'unavailable';
  try {
    if ((await permission(true)) !== 'granted') return 'denied';
    const token = await nativeToken();
    await savePushPreference(true);
    await reconnect(api, 'enable', token);
    return await readPushState();
  } catch {
    return 'failed';
  } finally {
    changed();
  }
}

export function usePushRecovery(api: Api): void {
  useEffect(() => {
    if (!pushPlatform()) return;
    const retries = new Map<string, ReturnType<typeof setTimeout>>();
    const resume = () => {
      void reconnect(api, 'resume').catch(() => undefined);
    };
    const listener = AppState.addEventListener('change', (state) => {
      if (state === 'active') {
        for (const timer of retries.values()) clearTimeout(timer);
        retries.clear();
        resume();
      }
    });
    const rotation = Notifications.addPushTokenListener(({ data }) => {
      if (fetchingToken || typeof data !== 'string' || !data) return;
      void reconnect(api, 'rotate', data).catch(() => undefined);
    });
    // Retry a transient failure once per foreground visit. Do not poll for permissions.
    const retryOnFailure = onPushStateChange((failedId) => {
      if (!failedId || retries.has(failedId)) return;
      retries.set(
        failedId,
        setTimeout(() => {
          if (AppState.currentState === 'background') return;
          void loadJob(failedId)
            .then((job) => {
              if (job?.notificationStatus === 'failed' && isCurrent(job))
                return registerForJobNotifications(api, failedId, job.token, { prompt: false });
            })
            .catch(() => undefined);
        }, 8000),
      );
    });
    resume();
    return () => {
      listener.remove();
      rotation.remove();
      retryOnFailure();
      for (const timer of retries.values()) clearTimeout(timer);
    };
  }, [api]);
}

/** Opt out now, including future searches. Retain failed revocations for a retry. */
export async function revokeJobNotifications(api: Api): Promise<boolean> {
  try {
    return await queuePush(async () => {
      const jobs = await listJobs();
      if (pushPlatform()) await savePushPreference(false);
      for (const job of jobs) {
        await updateJob(job.jobId, job.token, { notificationsDisabled: true });
      }
      const current = await loadPushRegistration();
      const pending: string[] = [];
      for (const jobId of current?.jobIds ?? []) {
        const job = jobs.find((j) => j.jobId === jobId);
        if (!job) continue;
        try {
          await api.unregisterNotification(jobId, job.token);
        } catch (err) {
          if (err instanceof ApiClientError && (err.status === 404 || err.status === 410)) continue;
          pending.push(jobId);
        }
      }
      if (current) await savePushRegistration({ ...current, jobIds: pending });
      if (pushPlatform() === 'android') {
        await Notifications.unregisterForNotificationsAsync().catch(() => undefined);
      }
      return pending.length === 0;
    });
  } catch {
    return false;
  } finally {
    changed();
  }
}
