import { useEffect, useRef, useState } from 'react';
import { Image, KeyboardAvoidingView, Platform, ScrollView, Switch, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { SafeAreaView } from 'react-native-safe-area-context';
import { ApiClientError } from '@onbusiness/api-client';
import {
  EMPTY_PREFERENCES,
  INDIAN_STATES_AND_UTS,
  friendlyError,
  type LocalSellerPreferences,
} from '@onbusiness/shared-types';
import { useApi } from '../src/api';
import { Chip, Field, TriChoice, parseWholeNumber } from '../src/components/form';
import { AppButton, AppText, Banner, Card, Skeleton } from '../src/components/ui';
import { registerForJobNotifications } from '../src/notifications';
import { config } from '../src/config';
import {
  loadPreferences,
  loadPushPreference,
  saveJob,
  savePreferences,
  savePushPreference,
} from '../src/storage';
import { finishShortlist, pendingShortlist, prepareShortlist } from '../src/shortlist';
import { useTheme } from '../src/theme';

const CAPABILITY_LIMIT = 300;
function invalid(text: string, max: number) {
  if (!text.trim()) return false;
  const n = parseWholeNumber(text);
  return n === null || n > max;
}
function message(e: unknown) {
  if (!(e instanceof ApiClientError)) return 'Could not save on this device. Please try again.';
  if (e.status === 429 && e.code === 'rate_limited' && e.retryAfterSeconds) {
    const minutes = Math.ceil(e.retryAfterSeconds / 60);
    return `This network has reached its analysis limit. Try again in about ${minutes} min. You can still browse tenders.`;
  }
  const wait =
    e.status === 429 && e.retryAfterSeconds
      ? ' (try again in about ' + Math.ceil(e.retryAfterSeconds / 60) + ' min)'
      : '';
  return friendlyError(e.code) + wait;
}

export default function Preferences() {
  const api = useApi();
  const router = useRouter();
  const { spacing, colors } = useTheme();
  const params = useLocalSearchParams<{ q?: string; v?: string }>();
  const query = typeof params.q === 'string' ? params.q.trim() : '';
  const version =
    typeof params.v === 'string' && /^\d{1,12}$/.test(params.v) ? Number(params.v) : undefined;
  const [prefs, setPrefs] = useState<LocalSellerPreferences | null>(null);
  const [emd, setEmd] = useState('');
  const [turnover, setTurnover] = useState('');
  const [years, setYears] = useState('');
  const [statesOpen, setStatesOpen] = useState(false);
  const [stateFilter, setStateFilter] = useState('');
  const [advanced, setAdvanced] = useState(false);
  const [busy, setBusy] = useState(false);
  const saving = useRef(false);
  const live = useRef(false);
  const [error, setError] = useState<string | null>(null);
  const [started, setStarted] = useState(false);
  const [alerts, setAlerts] = useState(false);
  const alertsAvailable = Boolean(query && config.pushAvailable);
  const changedAlerts = useRef(false);
  const [failedLoad, setFailedLoad] = useState(false);
  const [loadAttempt, reload] = useState(0);

  useEffect(() => {
    live.current = true;
    let active = true;
    setFailedLoad(false);
    if (alertsAvailable) {
      void loadPushPreference()
        .then((preference) => {
          if (active && !changedAlerts.current) setAlerts(preference ?? Platform.OS !== 'android');
        })
        .catch(() => undefined);
    }
    void loadPreferences()
      .then((p) => {
        if (!active) return;
        setPrefs(p);
        setEmd(p.max_emd_inr?.toString() ?? '');
        setTurnover(p.turnover_lakh?.toString() ?? '');
        setYears(p.experience_years?.toString() ?? '');
        setAdvanced(p.turnover_lakh !== null || p.experience_years !== null);
      })
      .catch(() => {
        if (active) setFailedLoad(true);
      });
    const pending = pendingShortlist(api, query, version);
    if (pending)
      void pending.then(
        (job) => {
          if (active) setStarted(Boolean(job));
        },
        (e) => {
          if (active && !saving.current) setError(message(e));
        },
      );
    return () => {
      live.current = false;
      active = false;
    };
  }, [api, query, version, loadAttempt, alertsAvailable]);

  if (failedLoad)
    return (
      <View style={{ padding: spacing.md }}>
        <Banner
          tone="danger"
          message="Your saved profile could not be opened."
          action={{ label: 'Try again', onPress: () => reload((n) => n + 1) }}
        />
      </View>
    );
  if (!prefs) return <Skeleton lines={6} testID="prefs-skeleton" />;
  const update = (patch: Partial<LocalSellerPreferences>) => setPrefs({ ...prefs, ...patch });
  const selected = prefs.service_states;
  const states = statesOpen
    ? INDIAN_STATES_AND_UTS.filter((s) =>
        s.toLowerCase().includes(stateFilter.trim().toLowerCase()),
      )
    : selected;
  const invalidEmd = invalid(emd, 10_000_000_000);
  const invalidTurnover = invalid(turnover, 10_000_000);
  const invalidYears = invalid(years, 100);
  const disabled = invalidEmd || invalidTurnover || invalidYears;

  const submit = async () => {
    if (disabled || saving.current) return;
    saving.current = true;
    setBusy(true);
    setError(null);
    try {
      const final: LocalSellerPreferences = {
        ...EMPTY_PREFERENCES,
        ...prefs,
        capabilities: prefs.capabilities.trim().slice(0, CAPABILITY_LIMIT),
        max_emd_inr: parseWholeNumber(emd),
        turnover_lakh: parseWholeNumber(turnover),
        experience_years: parseWholeNumber(years),
      };
      await savePreferences(final);
      if (!live.current) return;
      if (!query) {
        router.canGoBack() ? router.back() : router.replace('/');
        return;
      }
      const job = await prepareShortlist(api, query, version);
      if (!live.current) return;
      if (alertsAvailable && alerts && changedAlerts.current) await savePushPreference(true);
      await saveJob({
        ...job,
        preferences: final,
        awaitingPreferences: false,
        includeSearchIntent: true,
        notificationsDisabled: alertsAvailable && !alerts,
      });
      finishShortlist(query);
      if (!live.current) return;
      router.replace('/analysis/' + encodeURIComponent(job.jobId));
      if (alertsAvailable && alerts)
        void registerForJobNotifications(api, job.jobId, job.token, { prompt: true });
    } catch (e) {
      if (live.current) setError(message(e));
    } finally {
      saving.current = false;
      if (live.current) setBusy(false);
    }
  };

  return (
    <SafeAreaView
      style={{ flex: 1, backgroundColor: colors.background }}
      edges={['bottom', 'left', 'right']}
    >
      <KeyboardAvoidingView
        behavior={Platform.OS === 'ios' ? 'padding' : undefined}
        style={{ flex: 1 }}
      >
        <ScrollView
          testID="prefs-scroll"
          keyboardShouldPersistTaps="handled"
          contentContainerStyle={{
            width: '100%',
            maxWidth: 760,
            alignSelf: 'center',
            padding: spacing.md,
            gap: spacing.md,
            paddingBottom: spacing.xl,
          }}
        >
          <View style={{ gap: spacing.sm }}>
            <AppText variant="display" accessibilityRole="header">
              {query ? 'Get important points' : 'Business profile'}
            </AppText>
            {query ? (
              <AppText variant="headline" tone="accent">
                {query}
              </AppText>
            ) : null}
            <AppText variant="callout" tone="secondary">
              {started ? 'Document checks have started. ' : ''}All answers are optional. Confirm
              below to start checking PDFs for technical disqualification risks.
            </AppText>
          </View>
          <Card style={{ gap: spacing.md }}>
            <AppText variant="headline" accessibilityRole="header">
              Supply and delivery
            </AppText>
            <Field
              testID="capabilities-input"
              label="What should we look for?"
              help="Use your own words. Add capacity, specifications, certifications, a nearby city or your delivery radius to help rank relevant bids."
              placeholder="Installation included within 80 km of Jaipur. I can supply 150 units a month."
              multiline
              maxLength={CAPABILITY_LIMIT}
              value={prefs.capabilities}
              onChangeText={(text) => update({ capabilities: text.slice(0, CAPABILITY_LIMIT) })}
            />
            <View style={{ gap: spacing.sm }}>
              <AppText variant="label">States you can serve</AppText>
              <AppText variant="caption" tone="secondary">
                {selected.length
                  ? selected.length + ' selected. Tap again to remove.'
                  : 'All locations included until you choose a state.'}
              </AppText>
              {statesOpen ? (
                <Field
                  testID="state-search"
                  label="Find a state or union territory"
                  placeholder="Search locations"
                  value={stateFilter}
                  onChangeText={setStateFilter}
                  autoCorrect={false}
                />
              ) : null}
              {states.length ? (
                <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm }}>
                  {states.map((s) => (
                    <Chip
                      key={s}
                      label={s}
                      selected={selected.includes(s)}
                      onPress={() =>
                        update({
                          service_states: selected.includes(s)
                            ? selected.filter((v) => v !== s)
                            : [...selected, s],
                        })
                      }
                    />
                  ))}
                </View>
              ) : statesOpen ? (
                <AppText tone="secondary">No matching location.</AppText>
              ) : null}
              <AppButton
                kind="secondary"
                icon={statesOpen ? 'checkmark' : 'location-outline'}
                label={
                  statesOpen ? 'Done selecting locations' : 'Show all states and union territories'
                }
                onPress={() => {
                  setStatesOpen(!statesOpen);
                  setStateFilter('');
                }}
              />
            </View>
          </Card>
          <Card style={{ gap: spacing.md }}>
            <AppText variant="headline" accessibilityRole="header">
              Bid eligibility
            </AppText>
            <Field
              testID="emd-input"
              label="Maximum EMD (₹)"
              help="The earnest money deposit you can pay. Leave blank for no limit."
              placeholder="e.g. 1,00,000"
              value={emd}
              onChangeText={setEmd}
              keyboardType="number-pad"
              inputMode="numeric"
              error={invalidEmd ? 'Use whole rupees from 0 to 10,00,00,00,000.' : undefined}
            />
            <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6 }}>
              {['0', '25000', '50000', '100000'].map((n) => (
                <Chip
                  key={n}
                  label={n === '0' ? 'No EMD' : 'Up to ₹' + Number(n).toLocaleString('en-IN')}
                  selected={emd === n}
                  onPress={() => setEmd(emd === n ? '' : n)}
                />
              ))}
            </View>
            <TriChoice
              testID="startup"
              label="DPIIT-recognised startup?"
              value={prefs.dpiit_startup}
              onChange={(v) => update({ dpiit_startup: v })}
            />
            <TriChoice
              testID="mse"
              label="Registered micro or small enterprise (MSE)?"
              value={prefs.mse}
              onChange={(v) => update({ mse: v })}
            />
            <AppText variant="caption" tone="secondary">
              MSE and startup exemptions depend on each tender. Check the requested proof.
            </AppText>
            <AppButton
              kind="ghost"
              icon={advanced ? 'chevron-up' : 'chevron-down'}
              label={
                advanced ? 'Hide turnover and experience' : 'Add turnover and experience (optional)'
              }
              disabled={invalidYears || invalidTurnover}
              onPress={() => setAdvanced(!advanced)}
            />
            {advanced ? (
              <View style={{ gap: spacing.md }}>
                <Field
                  testID="turnover-input"
                  label="Average annual turnover (₹ lakh)"
                  value={turnover}
                  onChangeText={setTurnover}
                  keyboardType="number-pad"
                  inputMode="numeric"
                  error={
                    invalidTurnover ? 'Enter a whole number up to 1,00,00,000 lakh.' : undefined
                  }
                />
                <Field
                  testID="experience-input"
                  label="Years of experience"
                  value={years}
                  onChangeText={setYears}
                  keyboardType="number-pad"
                  inputMode="numeric"
                  error={invalidYears ? 'Enter a whole number between 0 and 100.' : undefined}
                />
              </View>
            ) : null}
          </Card>
          <AppText variant="caption" tone="secondary">
            {Platform.OS === 'web'
              ? 'This tab keeps your profile in memory until reload.'
              : 'Your profile is saved on this device.'}{' '}
            When you confirm a shortlist, our server sends the search and your answers to Amazon
            Bedrock in the US for ranking. Leave out personal and confidential details.
          </AppText>
          {alertsAvailable ? (
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: spacing.md }}>
              <Image
                accessible={false}
                source={require('../assets/supply/bell.webp')}
                style={{ width: 44, height: 44 }}
              />
              <View style={{ flex: 1, gap: spacing.xs }}>
                <AppText variant="label">Notify me when checks are ready</AppText>
                <AppText variant="caption" tone="secondary">
                  You can leave the app. Tap the alert to compare your matches. Your search and
                  answers stay private on the lock screen.
                </AppText>
              </View>
              <Switch
                testID="notify-when-ready"
                accessibilityLabel="Notify me when checks are ready"
                accessibilityState={{ checked: alerts }}
                value={alerts}
                disabled={busy}
                onValueChange={(value) => {
                  changedAlerts.current = true;
                  setAlerts(value);
                }}
              />
            </View>
          ) : null}
          {error ? <Banner testID="prefs-error" tone="danger" message={error} /> : null}
          <AppButton
            testID="prefs-submit"
            icon={query ? 'sparkles-outline' : 'save-outline'}
            label={query ? 'Read PDFs and get important points' : 'Save preferences'}
            busy={busy}
            disabled={disabled}
            onPress={() => void submit()}
          />
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}
