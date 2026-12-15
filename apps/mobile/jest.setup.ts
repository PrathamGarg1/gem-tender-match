/* eslint-disable @typescript-eslint/no-require-imports */

jest.mock('expo-secure-store', () => {
  const store = new Map<string, string>();
  return {
    __store: store,
    AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY: 1,
    getItemAsync: jest.fn(async (key: string) => store.get(key) ?? null),
    setItemAsync: jest.fn(async (key: string, value: string) => {
      store.set(key, value);
    }),
    deleteItemAsync: jest.fn(async (key: string) => {
      store.delete(key);
    }),
  };
});

jest.mock('@react-native-community/netinfo', () =>
  require('@react-native-community/netinfo/jest/netinfo-mock.js'),
);

jest.mock('expo-notifications', () => {
  const state = {
    lastResponse: null as unknown,
    permission: 'undetermined' as 'granted' | 'denied' | 'undetermined',
    requestResult: 'granted' as 'granted' | 'denied',
    token: { type: 'android', data: 'native-device-token-123456' },
  };
  return {
    __state: state,
    DEFAULT_ACTION_IDENTIFIER: 'expo.modules.notifications.actions.DEFAULT',
    AndroidImportance: { NONE: 0, DEFAULT: 3, HIGH: 4 },
    addPushTokenListener: jest.fn(() => ({ remove: jest.fn() })),
    unregisterForNotificationsAsync: jest.fn(async () => undefined),
    setNotificationHandler: jest.fn(),
    setNotificationChannelAsync: jest.fn(async () => null),
    useLastNotificationResponse: () => state.lastResponse,
    clearLastNotificationResponse: jest.fn(() => {
      state.lastResponse = null;
    }),
    getPermissionsAsync: jest.fn(async () => ({
      status: state.permission,
      granted: state.permission === 'granted',
    })),
    requestPermissionsAsync: jest.fn(async () => {
      state.permission = state.requestResult;
      return { status: state.permission, granted: state.permission === 'granted' };
    }),
    getDevicePushTokenAsync: jest.fn(async () => state.token),
  };
});

jest.mock('expo-device', () => ({ isDevice: true }));
jest.mock('expo-web-browser', () => ({
  openBrowserAsync: jest.fn(async () => ({ type: 'opened' })),
}));

jest.mock('expo-crypto', () => {
  let counter = 0;
  return {
    randomUUID: jest.fn(() => {
      counter += 1;
      return `00000000-0000-4000-8000-${String(counter).padStart(12, '0')}`;
    }),
  };
});

jest.mock('./src/api', () => ({
  ApiProvider: ({ children }: { children: unknown }) => children,
  useApi: () => (globalThis as unknown as { __testApi: unknown }).__testApi,
}));
