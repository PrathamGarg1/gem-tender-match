import { useCallback, useState } from 'react';
import { Alert, Linking, ScrollView } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import * as Notifications from 'expo-notifications';
import * as WebBrowser from 'expo-web-browser';
import { clearCachedRecommendations } from '../src/analysis';
import { AppButton, AppText, Banner, Card, SectionTitle } from '../src/components/ui';
import { appVersion, config } from '../src/config';
import { useApi } from '../src/api';
import { revokeJobNotifications } from '../src/notifications';
import { deleteAllLocalData, loadPushRegistration } from '../src/storage';
import { useTheme } from '../src/theme';

type Permission = 'granted' | 'denied' | 'undetermined';

const PERMISSION_TEXT: Record<Permission, string> = {
  granted: 'On. You will be told when an analysis is ready.',
  denied: 'Off. Turn notifications on in your phone settings to be told when an analysis is ready.',
  undetermined: 'Not set. We will ask when you start an analysis.',
};

const PUSH_UNAVAILABLE_TEXT =
  'Not available in this version of the app. Keep the analysis screen open, or reopen it later from the home screen, to see results.';

export default function Settings() {
  const router = useRouter();
  const api = useApi();
  const { spacing } = useTheme();
  const [permission, setPermission] = useState<Permission>('undetermined');
  const [registered, setRegistered] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const [deleted, setDeleted] = useState(false);

  useFocusEffect(
    useCallback(() => {
      void Notifications.getPermissionsAsync().then((p) => setPermission(p.status as Permission));
      void loadPushRegistration().then((push) => setRegistered(Boolean(push?.jobIds.length)));
    }, []),
  );

  const turnOffNotifications = async () => {
    setRevoking(true);
    try {
      await revokeJobNotifications(api);
      setRegistered(false);
    } finally {
      setRevoking(false);
    }
  };

  const confirmDelete = () => {
    Alert.alert(
      'Delete data on this phone?',
      'This removes recent searches, saved preferences, analysis keys and cached recommendations from this phone.',
      [
        { text: 'Cancel', style: 'cancel' },
        {
          text: 'Delete',
          style: 'destructive',
          onPress: () => {
            void (async () => {
              await revokeJobNotifications(api);
              await deleteAllLocalData();
              setRegistered(false);
              clearCachedRecommendations();
              setDeleted(true);
            })();
          },
        },
      ],
    );
  };

  return (
    <ScrollView
      contentContainerStyle={{ padding: spacing.md, gap: spacing.md, paddingBottom: spacing.xxl }}
    >
      <Card>
        <SectionTitle>Notifications</SectionTitle>
        <AppText testID="notification-state">
          {config.pushAvailable ? PERMISSION_TEXT[permission] : PUSH_UNAVAILABLE_TEXT}
        </AppText>
        {config.pushAvailable && permission === 'denied' ? (
          <AppButton
            kind="secondary"
            label="Open phone settings"
            onPress={() => void Linking.openSettings()}
          />
        ) : null}
        {registered ? (
          <AppButton
            testID="revoke-notifications"
            kind="secondary"
            icon="notifications-off-outline"
            label="Stop notifications for current analyses"
            accessibilityHint="Removes this phone's notification registration from our server"
            busy={revoking}
            onPress={() => void turnOffNotifications()}
          />
        ) : null}
      </Card>

      <Card>
        <SectionTitle>Your data</SectionTitle>
        <AppText variant="callout">
          You do not need an account. Your searches, preferences and analysis keys are kept only on
          this phone.
        </AppText>
        <AppText variant="callout">
          When you search, the words you type are sent to our server to find matching tenders and
          are not saved or logged. When you ask for best matches, your preferences are sent once to
          Amazon Bedrock in the United States (us-east-1) to rank tenders, and are not saved.
        </AppText>
        <AppText variant="callout">
          If you allow notifications, your phone&apos;s notification address is kept in protected
          form for at most 24 hours, only to tell you an analysis is ready. Analyses expire after 24
          hours.
        </AppText>
        <AppButton
          kind="ghost"
          icon="open-outline"
          label="Privacy policy"
          onPress={() => void WebBrowser.openBrowserAsync(config.privacyPolicyUrl)}
        />
      </Card>

      <Card>
        <SectionTitle>Delete data on this phone</SectionTitle>
        {deleted ? (
          <Banner
            testID="deleted"
            tone="positive"
            message="Searches, preferences, analysis keys and cached recommendations were deleted."
          />
        ) : null}
        <AppButton
          testID="delete-data"
          kind="danger"
          icon="trash-outline"
          label="Delete my data"
          onPress={confirmDelete}
        />
      </Card>

      <AppText variant="caption" tone="secondary" testID="app-version">
        {`Version ${appVersion}${config.appEnv === 'production' ? '' : ` (${config.appEnv})`}. Not affiliated with GeM or the Government of India.`}
      </AppText>
      <AppButton kind="ghost" label="Back to search" onPress={() => router.back()} />
    </ScrollView>
  );
}
