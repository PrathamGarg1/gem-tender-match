import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { ApiProvider, useApi } from '../src/api';
import { useNotificationRouting, usePushRecovery } from '../src/notifications';
import { useTheme } from '../src/theme';

function RootStack() {
  const { colors, dark } = useTheme();
  const api = useApi();
  useNotificationRouting();
  usePushRecovery(api);
  return (
    <>
      <StatusBar style={dark ? 'light' : 'dark'} />
      <Stack
        screenOptions={{
          headerTitleAlign: 'center',
          headerShadowVisible: false,
          headerStyle: { backgroundColor: colors.background },
          headerTintColor: colors.primary,
          headerTitleStyle: { color: colors.textPrimary },
          contentStyle: { backgroundColor: colors.background },
          headerBackButtonDisplayMode: 'minimal',
        }}
      >
        <Stack.Screen name="index" options={{ title: 'OnBusiness Tenders', headerShown: false }} />
        <Stack.Screen name="results" options={{ title: 'Search results' }} />
        <Stack.Screen
          name="preferences"
          options={{
            title: 'Your preferences',
            presentation: 'modal',
          }}
        />
        <Stack.Screen name="analysis/[jobId]" options={{ title: 'Your shortlist' }} />
        <Stack.Screen name="tender/[bid]" options={{ title: 'Tender details' }} />
        <Stack.Screen name="settings" options={{ title: 'Settings and privacy' }} />
      </Stack>
    </>
  );
}

export default function RootLayout() {
  return (
    <SafeAreaProvider>
      <ApiProvider>
        <RootStack />
      </ApiProvider>
    </SafeAreaProvider>
  );
}
