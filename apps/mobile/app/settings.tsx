import { useCallback, useState } from 'react';
import { Alert, AppState, Linking, Platform, ScrollView } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import * as WebBrowser from 'expo-web-browser';
import { clearCachedRecommendations } from '../src/analysis';
import { AppButton, AppText, Banner, Card, SectionTitle } from '../src/components/ui';
import { appVersion, config } from '../src/config';
import { useApi } from '../src/api';
import {
  enableNotifications,
  onPushStateChange,
  readPushState,
  revokeJobNotifications,
  type PushState,
} from '../src/notifications';
import { deleteAllLocalData, loadPushRegistration } from '../src/storage';
import { clearShortlists } from '../src/shortlist';
import { useTheme } from '../src/theme';

const PERMISSION_TEXT: Record<PushState, string> = {
  registered: 'On. Tap an alert to open the tender checks on this phone.',
  ready: 'Ready for your next analysis. We’ll send an alert when the tender checks finish.',
  pending: 'Connecting this phone for alerts…',
  denied: 'Off. Allow notifications in your phone settings to get tender alerts.',
  off: 'Off. You can turn alerts back on at any time.',
  failed: 'Could not connect this phone for alerts. Your analysis will still run.',
  undetermined: 'Get an alert when your tender checks are ready, even with the app closed.',
  unavailable:
    'Not available in this version of the app. Reopen your analysis from the home screen to see results.',
};

function AndroidDownload() {
  const api = useApi();
  const [url, setUrl] = useState<string | null>(null);
  useFocusEffect(
    useCallback(() => {
      const controller = new AbortController();
      void api
        .androidDownload(controller.signal)
        .catch(() => null)
        .then((file) => {
          if (!controller.signal.aborted) setUrl(file);
        });
      return () => controller.abort();
    }, [api]),
  );
  if (!url) return null;
  return (
    <Card>
      <SectionTitle>OnBusiness Tenders for Android</SectionTitle>
      <AppText variant="callout" tone="secondary">
        Install the app or update a previous APK without losing your saved searches. If you
        installed through Google Play, use Play for updates.
      </AppText>
      <AppButton
        kind="secondary"
        label="Download Android APK"
        icon="download-outline"
        onPress={() => window.location.assign(url)}
      />
    </Card>
  );
}

export default function Settings() {
  const router = useRouter();
  const api = useApi();
  const { spacing } = useTheme();
  const [permission, setPermission] = useState<PushState>('undetermined');
  const [registered, setRegistered] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const [enabling, setEnabling] = useState(false);
  const [deleted, setDeleted] = useState(false);
  const [notice, setNotice] = useState('');
  const [confirming, setConfirming] = useState(false);
  const [deleting, setDeleting] = useState(false);

  useFocusEffect(
    useCallback(() => {
      let active = true;
      let revision = 0;
      const refresh = () => {
        const current = ++revision;
        if (!config.pushAvailable) return;
        void Promise.all([readPushState(), loadPushRegistration()])
          .then(([state, push]) => {
            if (!active || current !== revision) return;
            setPermission(state);
            setRegistered(Boolean(push?.jobIds.length));
          })
          .catch(() => {
            if (active && current === revision) setPermission('failed');
          });
      };
      refresh();
      const unsubscribe = onPushStateChange(refresh);
      const listener = AppState.addEventListener('change', (s) => {
        if (s === 'active') refresh();
      });
      return () => {
        active = false;
        unsubscribe();
        listener.remove();
      };
    }, []),
  );

  const turnOnNotifications = async () => {
    setEnabling(true);
    setNotice('');
    const status = await enableNotifications(api);
    setPermission(status);
    if (status === 'failed') setNotice('Check your connection and try enabling alerts again.');
    setEnabling(false);
  };

  const turnOffNotifications = async () => {
    setRevoking(true);
    const done = await revokeJobNotifications(api);
    setPermission('off');
    setRegistered(!done);
    setNotice(done ? '' : 'Could not stop every notification. Reconnect and try again.');
    setRevoking(false);
  };

  const remove = async () => {
    setConfirming(false);
    setDeleting(true);
    setNotice('');
    try {
      clearShortlists();
      clearCachedRecommendations();
      const revoked = await revokeJobNotifications(api);
      await deleteAllLocalData();
      setRegistered(false);
      setDeleted(true);
      if (!revoked)
        setNotice(
          'Local data was cleared. A pending notification may still arrive before its registration expires within 24 hours.',
        );
    } catch {
      setNotice('Could not remove all local data. Please try again.');
    } finally {
      setDeleting(false);
    }
  };
  const confirmDelete = () => {
    if (Platform.OS === 'web') {
      setConfirming(true);
      return;
    }
    Alert.alert(
      'Delete data on this phone?',
      'This removes your products, recent searches, preferences, analysis keys and cached recommendations from this phone.',
      [
        { text: 'Cancel', style: 'cancel' },
        { text: 'Delete', style: 'destructive', onPress: () => void remove() },
      ],
    );
  };

  return (
    <ScrollView
      contentContainerStyle={{
        width: '100%',
        maxWidth: 760,
        alignSelf: 'center',
        padding: spacing.md,
        gap: spacing.md,
        paddingBottom: spacing.xxl,
      }}
    >
      <Card>
        <SectionTitle>Business profile</SectionTitle>
        <AppText variant="callout" tone="secondary">
          Update your supply capabilities, locations and bid limits for future searches.
        </AppText>
        <AppButton
          kind="secondary"
          label="Edit preferences"
          icon="options-outline"
          onPress={() => router.push('/preferences')}
        />
      </Card>
      {notice ? <Banner tone="caution" message={notice} /> : null}
      {Platform.OS === 'web' ? <AndroidDownload /> : null}
      <Card>
        <SectionTitle>Notifications</SectionTitle>
        <AppText testID="notification-state">
          {Platform.OS === 'web'
            ? 'Keep this tab open during analysis. Results appear here automatically.'
            : PERMISSION_TEXT[config.pushAvailable ? permission : 'unavailable']}
        </AppText>
        {config.pushAvailable && ['off', 'undetermined', 'failed'].includes(permission) ? (
          <AppButton
            testID="enable-notifications"
            icon="notifications-outline"
            label={permission === 'failed' ? 'Retry alerts' : 'Turn on notifications'}
            busy={enabling}
            disabled={deleting || revoking}
            onPress={() => void turnOnNotifications()}
          />
        ) : null}
        {config.pushAvailable && permission === 'denied' ? (
          <AppButton
            kind="secondary"
            label="Open phone settings"
            onPress={() => void Linking.openSettings()}
          />
        ) : null}
        {config.pushAvailable &&
        (registered || ['ready', 'registered', 'pending'].includes(permission)) ? (
          <AppButton
            testID="revoke-notifications"
            kind="secondary"
            icon="notifications-off-outline"
            label={
              registered && permission === 'off'
                ? 'Retry stopping notifications'
                : 'Turn off notifications'
            }
            accessibilityHint="Removes this phone's notification registration from our server"
            busy={revoking}
            disabled={deleting || enabling}
            onPress={() => void turnOffNotifications()}
          />
        ) : null}
      </Card>

      <Card>
        <SectionTitle>Your data</SectionTitle>
        <AppText variant="callout">
          {Platform.OS === 'web'
            ? 'This tab keeps searches, preferences and analysis keys in memory until the page is reloaded.'
            : 'You do not need an account. Your searches, preferences and analysis keys are saved in secure storage on this phone.'}
        </AppText>
        <AppText variant="callout">
          Our server uses your search to find tenders. When you confirm a shortlist, it sends your
          search, answers and short tender summaries to Amazon Bedrock in the United States
          (us-east-1) for ranking. The app server does not save your search or answers in its
          database or logs. It can reuse the ranking in memory for five minutes if you reconnect.
        </AppText>
        <AppText variant="callout">
          {config.pushAvailable
            ? 'Optional alerts use Firebase and Amazon SNS. We keep a protected reference to this phone for up to 24 hours. Alerts contain no search terms or answers. '
            : ''}
          Analyses expire after 24 hours.
        </AppText>
        <AppButton
          kind="ghost"
          icon="open-outline"
          label="Privacy policy"
          onPress={() => void WebBrowser.openBrowserAsync(config.privacyPolicyUrl)}
        />
      </Card>

      <Card>
        <SectionTitle>
          {Platform.OS === 'web' ? 'Clear this session' : 'Delete data on this phone'}
        </SectionTitle>
        {deleted ? (
          <Banner
            testID="deleted"
            tone="positive"
            message="Searches, preferences, analysis keys and cached recommendations were deleted."
          />
        ) : null}
        {confirming ? (
          <Banner
            tone="caution"
            title="Clear this session?"
            message="Your saved answers and analyses will be removed from this tab."
            action={{ label: 'Cancel', onPress: () => setConfirming(false) }}
          />
        ) : null}
        <AppButton
          testID="delete-data"
          kind="danger"
          icon="trash-outline"
          label={confirming ? 'Confirm deletion' : 'Delete my data'}
          busy={deleting}
          disabled={revoking}
          onPress={confirming ? () => void remove() : confirmDelete}
        />
      </Card>

      <AppText variant="caption" tone="secondary" testID="app-version">
        {`Version ${appVersion}${config.appEnv === 'production' ? '' : ` (${config.appEnv})`}. Not affiliated with GeM or the Government of India.`}
      </AppText>
      <AppButton kind="ghost" label="Back to search" onPress={() => router.back()} />
    </ScrollView>
  );
}
