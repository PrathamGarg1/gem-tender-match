import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { SafeAreaProvider } from 'react-native-safe-area-context';
import { ApiProvider } from '../src/api';
import { useNotificationRouting } from '../src/notifications';
import { useTheme } from '../src/theme';

function RootStack() {
  const { colors, dark } = useTheme();
  useNotificationRouting();
  return (
    <>
      <StatusBar style={dark ? 'light' : 'dark'} />
      <Stack
        screenOptions={{
          headerStyle: { backgroundColor: colors.surface },
          headerTintColor: colors.primary,
          headerTitleStyle: { color: colors.textPrimary },
          contentStyle: { backgroundColor: colors.background },
          headerBackButtonDisplayMode: 'minimal',
        }}
      >
        <Stack.Screen name="index" options={{ title: 'OnBusiness Tender Match' }} />
        <Stack.Screen name="results" options={{ title: 'Matching tenders' }} />
        <Stack.Screen
          name="preferences"
          options={{
            title: 'Your preferences',
            presentation: 'formSheet',
            sheetAllowedDetents: [0.9],
            sheetGrabberVisible: true,
          }}
        />
        <Stack.Screen name="analysis/[jobId]" options={{ title: 'Best matches' }} />
        <Stack.Screen name="tender/[bid]" options={{ title: 'Tender detail' }} />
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
