import { AppState, Linking, Platform, type AppStateStatus } from 'react-native';
import * as Device from 'expo-device';
import * as Notifications from 'expo-notifications';
import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';
import {
  ANDROID_CHANNEL_ID,
  enableNotifications,
  jobIdFromNotification,
  notificationPresentation,
  readPushState,
  registerForJobNotifications,
  revokeJobNotifications,
} from '../src/notifications';
import { loadJob, loadPushPreference, savePushPreference, updateJob } from '../src/storage';
import {
  JOB_ID,
  JOB_TOKEN,
  installApi,
  jobState,
  notificationState,
  resetDevice,
  searchResponse,
  secureStore,
  storeJob,
} from './helpers';

beforeEach(async () => {
  resetDevice();
  jest.clearAllMocks();
  await storeJob();
});
afterEach(() => {
  jest.restoreAllMocks();
});

it('supports GMS emulators and configures the channel before requesting Android permission', async () => {
  jest.replaceProperty(Platform, 'OS', 'android');
  jest.replaceProperty(Device, 'isDevice', false);
  await savePushPreference(true);
  const api = installApi();
  expect(await registerForJobNotifications(api, JOB_ID, JOB_TOKEN, { prompt: true })).toBe(
    'registered',
  );
  const channel = jest.mocked(Notifications.setNotificationChannelAsync);
  expect(channel).toHaveBeenCalledWith(
    ANDROID_CHANNEL_ID,
    expect.objectContaining({ importance: 4, sound: 'default' }),
  );
  expect(channel.mock.invocationCallOrder[0]).toBeLessThan(
    jest.mocked(Notifications.requestPermissionsAsync).mock.invocationCallOrder[0]!,
  );
  expect(api.registerNotification).toHaveBeenCalledWith(JOB_ID, JOB_TOKEN, {
    platform: 'android',
    native_device_token: notificationState().token.data,
  });
  expect(await readPushState()).toBe('registered');
  expect(JSON.stringify([...secureStore().values()])).not.toContain(notificationState().token.data);
});

it('recovers from transient Play Services startup without duplicate permission or job registration', async () => {
  jest.replaceProperty(Platform, 'OS', 'android');
  await savePushPreference(true);
  const api = installApi();
  jest
    .mocked(Notifications.getDevicePushTokenAsync)
    .mockRejectedValueOnce(new Error('java.io.IOException: SERVICE_NOT_AVAILABLE'));
  expect(await registerForJobNotifications(api, JOB_ID, JOB_TOKEN, { prompt: true })).toBe(
    'registered',
  );
  expect(Notifications.getDevicePushTokenAsync).toHaveBeenCalledTimes(2);
  expect(Notifications.requestPermissionsAsync).toHaveBeenCalledTimes(1);
  expect(api.registerNotification).toHaveBeenCalledTimes(1);
});

it('does not retry permanent configuration errors or claim alerts are ready', async () => {
  jest.replaceProperty(Platform, 'OS', 'android');
  const api = installApi();
  jest
    .mocked(Notifications.getDevicePushTokenAsync)
    .mockRejectedValueOnce(new Error('INVALID_SENDER'));
  expect(await enableNotifications(api)).toBe('failed');
  expect(Notifications.getDevicePushTokenAsync).toHaveBeenCalledTimes(1);
  expect(api.registerNotification).not.toHaveBeenCalled();
});

function androidPermission(canAskAgain: boolean) {
  jest.replaceProperty(Platform, 'OS', 'android');
  jest.spyOn(Platform, 'Version', 'get').mockReturnValue(34);
  return {
    status: 'denied',
    canAskAgain,
    granted: false,
    expires: 'never',
  } as Notifications.NotificationPermissionsStatus;
}

it('handles the Android 14 first-install denied but requestable state only after opt-in', async () => {
  const api = installApi();
  const initial = androidPermission(true);
  jest
    .mocked(Notifications.getPermissionsAsync)
    .mockResolvedValueOnce(initial)
    .mockResolvedValueOnce(initial);
  expect(await readPushState()).toBe('undetermined');
  expect(Notifications.requestPermissionsAsync).not.toHaveBeenCalled();
  expect(Notifications.getDevicePushTokenAsync).not.toHaveBeenCalled();
  expect(await registerForJobNotifications(api, JOB_ID, JOB_TOKEN, { prompt: true })).toBe(
    'registered',
  );
  expect(Notifications.requestPermissionsAsync).toHaveBeenCalledTimes(1);
  expect(api.registerNotification).toHaveBeenCalledTimes(1);
});

it('never re-prompts in the background or when Android has blocked the permission', async () => {
  const api = installApi();
  jest.mocked(Notifications.getPermissionsAsync).mockResolvedValueOnce(androidPermission(true));
  expect(await registerForJobNotifications(api, JOB_ID, JOB_TOKEN, { prompt: false })).toBe(
    'denied',
  );
  const blocked = {
    status: 'denied',
    canAskAgain: false,
    granted: false,
    expires: 'never',
  } as Notifications.NotificationPermissionsStatus;
  jest
    .mocked(Notifications.getPermissionsAsync)
    .mockResolvedValueOnce(blocked)
    .mockResolvedValueOnce(blocked);
  expect(await readPushState()).toBe('denied');
  expect(await registerForJobNotifications(api, JOB_ID, JOB_TOKEN, { prompt: true })).toBe(
    'denied',
  );
  expect(Notifications.requestPermissionsAsync).not.toHaveBeenCalled();
  expect(Notifications.getDevicePushTokenAsync).not.toHaveBeenCalled();
});

it('keeps alerts off when the user declines the Android system dialog', async () => {
  const api = installApi();
  jest.mocked(Notifications.getPermissionsAsync).mockResolvedValueOnce(androidPermission(true));
  notificationState().requestResult = 'denied';
  expect(await enableNotifications(api)).toBe('denied');
  expect(await loadPushPreference()).toBe(false);
  expect(await registerForJobNotifications(api, JOB_ID, JOB_TOKEN, { prompt: true })).toBe(
    'denied',
  );
  expect(Notifications.requestPermissionsAsync).toHaveBeenCalledTimes(1);
  expect(Notifications.getDevicePushTokenAsync).not.toHaveBeenCalled();
});

it('offers phone settings after Android locks a second refusal, preserving the in-app opt-out', async () => {
  const api = installApi();
  const listeners = new Set<(status: AppStateStatus) => void>();
  jest.spyOn(AppState, 'addEventListener').mockImplementation((_event, listener) => {
    const callback = listener as (status: AppStateStatus) => void;
    listeners.add(callback);
    return { remove: () => listeners.delete(callback) } as ReturnType<
      typeof AppState.addEventListener
    >;
  });
  const settings = jest.spyOn(Linking, 'openSettings').mockResolvedValue();
  androidPermission(false);
  notificationState().permission = 'denied';
  await savePushPreference(false);
  await renderRouter('./app', { initialUrl: '/settings' });
  const open = await screen.findByLabelText('Open phone settings');
  expect(screen.queryByTestId('enable-notifications')).toBeNull();
  await fireEvent.press(open);
  expect(settings).toHaveBeenCalledTimes(1);
  notificationState().permission = 'granted';
  await act(async () => {
    for (const listener of [...listeners]) listener('active');
  });
  expect(await screen.findByTestId('enable-notifications')).toBeTruthy();
  expect(await loadPushPreference()).toBe(false);
  expect(Notifications.requestPermissionsAsync).not.toHaveBeenCalled();
  expect(Notifications.getDevicePushTokenAsync).not.toHaveBeenCalled();
  expect(api.registerNotification).not.toHaveBeenCalled();
  api.job.mockResolvedValue(jobState('complete', 30, 30));
  await fireEvent.press(screen.getByTestId('enable-notifications'));
  await waitFor(() =>
    expect(screen.getByTestId('notification-state')).toHaveTextContent(
      /Ready for your next analysis/,
    ),
  );
  expect(await loadPushPreference()).toBe(true);
  expect(api.registerNotification).not.toHaveBeenCalled();
});

it('keeps a retry available after one refusal when the OS still allows prompting', async () => {
  await savePushPreference(false);
  jest.mocked(Notifications.getPermissionsAsync).mockResolvedValueOnce(androidPermission(true));
  expect(await readPushState()).toBe('off');
  expect(Notifications.requestPermissionsAsync).not.toHaveBeenCalled();
});

it('only quiets the matching analysis while it is visible and keeps the notification in the tray', () => {
  const data = { job_id: JOB_ID };
  const path = '/analysis/' + JOB_ID;
  expect(notificationPresentation(data, path, 'active')).toEqual({
    shouldShowBanner: false,
    shouldShowList: true,
    shouldPlaySound: false,
    shouldSetBadge: false,
  });
  for (const result of [
    notificationPresentation(data, path, 'background'),
    notificationPresentation(data, path, 'inactive'),
    notificationPresentation(data, '/analysis/different-id', 'active'),
    notificationPresentation(data, '/settings', 'active'),
    notificationPresentation({}, path, 'active'),
  ]) {
    expect(result).toMatchObject({
      shouldPlaySound: true,
      shouldShowBanner: true,
      shouldShowList: true,
    });
  }
});

it('starts Android alerts unchecked until this seller chooses alerts', async () => {
  androidPermission(true);
  const api = installApi();
  api.search.mockResolvedValue(searchResponse(50, true));
  api.job.mockResolvedValue(jobState('processing', 10, 1));
  await renderRouter('./app', { initialUrl: '/preferences?q=test' });
  expect((await screen.findByTestId('notify-when-ready')).props.accessibilityState.checked).toBe(
    false,
  );
  await fireEvent.press(screen.getByTestId('prefs-submit'));
  await fireEvent.press(await screen.findByLabelText('Stay in the app'));
  await screen.findByTestId('progress-title');
  expect((await loadJob(JOB_ID))?.notificationsDisabled).toBe(true);
  expect(Notifications.requestPermissionsAsync).not.toHaveBeenCalled();
  expect(api.registerNotification).not.toHaveBeenCalled();
});

it('respects a blocked Android channel even when app-level permission is granted', async () => {
  jest.replaceProperty(Platform, 'OS', 'android');
  notificationState().permission = 'granted';
  jest.mocked(Notifications.setNotificationChannelAsync).mockResolvedValueOnce({
    importance: Notifications.AndroidImportance.NONE,
  } as Notifications.NotificationChannel);
  const api = installApi();
  expect(await registerForJobNotifications(api, JOB_ID, JOB_TOKEN, { prompt: true })).toBe(
    'denied',
  );
  expect(Notifications.getDevicePushTokenAsync).not.toHaveBeenCalled();
  expect(api.registerNotification).not.toHaveBeenCalled();
});

it('coalesces a foreground resume and a registration, and never claims success for a failed PUT', async () => {
  notificationState().permission = 'granted';
  const api = installApi();
  api.registerNotification.mockRejectedValueOnce(new Error('network'));
  const register = () => registerForJobNotifications(api, JOB_ID, JOB_TOKEN, { prompt: false });
  expect(await Promise.all([register(), register()])).toEqual(['failed', 'failed']);
  expect(api.registerNotification).toHaveBeenCalledTimes(1);
  expect(await readPushState()).toBe('failed');
  api.job.mockResolvedValue(jobState('processing', 10, 2));
  expect(await enableNotifications(api)).toBe('registered');
  expect(api.registerNotification).toHaveBeenCalledTimes(2);
});

it('allows stopping a timed-out registration, retains the DELETE retry and blocks future jobs', async () => {
  notificationState().permission = 'granted';
  const api = installApi();
  api.registerNotification.mockRejectedValueOnce(new Error('timeout'));
  await registerForJobNotifications(api, JOB_ID, JOB_TOKEN, { prompt: true });
  api.unregisterNotification.mockRejectedValueOnce(new Error('offline'));
  expect(await revokeJobNotifications(api)).toBe(false);
  expect(await readPushState()).toBe('off');
  expect(secureStore().has('push.v1')).toBe(true);
  expect(await revokeJobNotifications(api)).toBe(true);
  expect(secureStore().has('push.v1')).toBe(false);
  await storeJob();
  expect(await registerForJobNotifications(api, JOB_ID, JOB_TOKEN, { prompt: true })).toBe(
    'denied',
  );
  expect(api.registerNotification).toHaveBeenCalledTimes(1);
  expect(api.unregisterNotification).toHaveBeenCalledTimes(2);
});

it('does not register an expired, finished or replaced analysis', async () => {
  notificationState().permission = 'granted';
  const api = installApi();
  const register = (token = JOB_TOKEN) =>
    registerForJobNotifications(api, JOB_ID, token, { prompt: false });
  expect(await register('other')).toBe('denied');
  await updateJob(JOB_ID, JOB_TOKEN, { expiresAt: '2020-01-01T00:00:00Z' });
  expect(await register()).toBe('denied');
  await updateJob(JOB_ID, JOB_TOKEN, { expiresAt: null, notificationStatus: 'finished' });
  expect(await register()).toBe('denied');
  expect(Notifications.getDevicePushTokenAsync).not.toHaveBeenCalled();
  expect(api.registerNotification).not.toHaveBeenCalled();
});

it('can enable from Settings without subscribing to old results, and turn off again', async () => {
  const api = installApi();
  api.job.mockResolvedValue(jobState('complete', 10, 10));
  await renderRouter('./app', { initialUrl: '/settings' });
  await fireEvent.press(await screen.findByTestId('enable-notifications'));
  await waitFor(() =>
    expect(screen.getByTestId('notification-state')).toHaveTextContent(
      /Ready for your next analysis/,
    ),
  );
  expect(api.registerNotification).not.toHaveBeenCalled();
  await fireEvent.press(await screen.findByTestId('revoke-notifications'));
  await waitFor(() => expect(screen.getByTestId('notification-state')).toHaveTextContent(/^Off\./));
});

it('sends a rotated token directly without recursively fetching the device token', async () => {
  notificationState().permission = 'granted';
  const api = installApi();
  api.job.mockResolvedValue(jobState('processing', 10, 4));
  await registerForJobNotifications(api, JOB_ID, JOB_TOKEN, { prompt: false });
  await renderRouter('./app', { initialUrl: '/settings' });
  await waitFor(() => expect(screen.getByTestId('notification-state')).toHaveTextContent(/^On\./));
  const handler = jest.mocked(Notifications.addPushTokenListener).mock.lastCall![0];
  await act(async () => {
    handler({ type: 'android', data: 'updated-native-device-token' });
  });
  await waitFor(() => expect(api.registerNotification).toHaveBeenCalledTimes(2));
  expect(api.registerNotification.mock.lastCall![2].native_device_token).toBe(
    'updated-native-device-token',
  );
  expect(Notifications.getDevicePushTokenAsync).toHaveBeenCalledTimes(1);
  expect(JSON.stringify([...secureStore().values()])).not.toContain('updated-native-device-token');
});

it('honours the per-analysis opt out even if the phone already allows notifications', async () => {
  const api = installApi();
  notificationState().permission = 'granted';
  api.search.mockResolvedValue(searchResponse(50, true));
  api.job.mockResolvedValue(jobState('processing', 10, 1));
  await renderRouter('./app', { initialUrl: '/preferences?q=test' });
  await fireEvent(await screen.findByTestId('notify-when-ready'), 'valueChange', false);
  await fireEvent.press(screen.getByTestId('prefs-submit'));
  await screen.findByTestId('progress-title');
  expect((await loadJob(JOB_ID))?.notificationsDisabled).toBe(true);
  expect(api.registerNotification).not.toHaveBeenCalled();
  expect(Notifications.getDevicePushTokenAsync).not.toHaveBeenCalled();
});

it('accepts the direct build’s validated job ID and rejects contradictory job links', () => {
  expect(
    jobIdFromNotification({ job_id: JOB_ID, url: `onbusinessgemdirect://analysis/${JOB_ID}` }),
  ).toBe(JOB_ID);
  expect(
    jobIdFromNotification({ job_id: 'wrong-job-id', url: `onbusinessgem://analysis/${JOB_ID}` }),
  ).toBeNull();
});

it('registers an Android job only after the seller chooses Notify me in the alert sheet', async () => {
  androidPermission(true);
  const api = installApi();
  api.search.mockResolvedValue(searchResponse(50, true));
  api.job.mockResolvedValue(jobState('processing', 10, 1));
  await renderRouter('./app', { initialUrl: '/preferences?q=Solar%20lights' });
  await fireEvent.press(await screen.findByTestId('prefs-submit'));
  await screen.findByText('Want to know when your shortlist is ready?');
  expect(api.search).not.toHaveBeenCalled();
  expect(api.registerNotification).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByLabelText('Notify me'));
  await waitFor(() => expect(api.registerNotification).toHaveBeenCalledTimes(1));
  expect((await loadJob(JOB_ID))?.notificationsDisabled).toBe(false);
});
