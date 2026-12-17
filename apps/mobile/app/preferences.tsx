import { picks } from '../src/products';
import { CheckIllustration, IllustratedHeading } from '../src/components/TenderArt';
import { useEffect, useRef, useState } from 'react';
import { productColors } from '@onbusiness/design-tokens';
import { Stack } from 'expo-router';
import {
  TextInput,
  Modal,
  Image,
  KeyboardAvoidingView,
  Platform,
  ScrollView,
  Switch,
  View,
} from 'react-native';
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
  const single = /^GEM\/\d{4}\/[BR]\/\d+$/i.test(query);
  const version =
    typeof params.v === 'string' && /^\d{1,12}$/.test(params.v) ? Number(params.v) : undefined;
  const [prefs, setPrefs] = useState<LocalSellerPreferences | null>(null);
  const [emd, setEmd] = useState('');
  const [turnover, setTurnover] = useState('');
  const [years, setYears] = useState('');
  const [showPrivacy, setShowPrivacy] = useState(false);
  const [statesOpen, setStatesOpen] = useState(false);
  const [stateFilter, setStateFilter] = useState('');
  const [busy, setBusy] = useState(false);
  const saving = useRef(false);
  const live = useRef(false);
  const [error, setError] = useState<string | null>(null);
  const [started, setStarted] = useState(false);
  const [prompt, setPrompt] = useState(false);
  const [ask, setAsk] = useState(false);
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
          if (active && !changedAlerts.current) {
            setAsk(preference === null && Platform.OS === 'android');
            setAlerts(preference ?? Platform.OS !== 'android');
          }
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

  const submit = async (notify = alerts) => {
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
      if (alertsAvailable && notify && changedAlerts.current) await savePushPreference(true);
      await saveJob({
        ...job,
        preferences: final,
        awaitingPreferences: false,
        includeSearchIntent: true,
        notificationsDisabled: alertsAvailable && !notify,
      });
      finishShortlist(query);
      if (!live.current) return;
      router.replace('/analysis/' + encodeURIComponent(job.jobId));
      if (alertsAvailable && notify)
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
      <Stack.Screen options={{ title: query ? 'Advanced Search' : 'Business profile' }} />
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
            {query ? (
              <>
                <View
                  style={{
                    backgroundColor: colors.primarySubtle,
                    borderRadius: 23,
                    padding: 16,
                    gap: 10,
                  }}
                >
                  <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
                    <View style={{ flex: 1, gap: 6 }}>
                      <AppText variant="label" tone="accent">
                        {query}
                      </AppText>
                      <AppText
                        accessibilityRole="header"
                        style={{
                          fontSize: 26,
                          lineHeight: 29,
                          letterSpacing: -1,
                          fontWeight: '700',
                        }}
                      >
                        {single ? 'Does this tender fit?' : 'Which tenders fit your business?'}
                      </AppText>
                    </View>
                    <CheckIllustration size={86} />
                  </View>
                  <AppText variant="callout">
                    We’ll check {single ? 'this bid' : 'the PDFs'} against your limits and flag
                    anything that could rule you out.
                  </AppText>
                  <AppText variant="label" tone="accent">
                    {[
                      selected.join(', ') || 'All India',
                      prefs.mse ? 'MSE' : null,
                      prefs.dpiit_startup ? 'Startup' : null,
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </AppText>
                </View>
                <AppText variant="headline" style={{ marginTop: 8 }}>
                  What should we look for?
                </AppText>
                <AppText variant="callout" tone="secondary">
                  Add your city, capacity or certificates in English or Hinglish. Be as specific as
                  you like.
                </AppText>
              </>
            ) : (
              <AppText variant="display" accessibilityRole="header">
                Business profile
              </AppText>
            )}
            {query ? (
              <>
                <TextInput
                  testID="capabilities-input"
                  accessibilityLabel="What should we look for?"
                  style={{
                    minHeight: 112,
                    textAlignVertical: 'top',
                    borderWidth: 1,
                    borderColor: colors.textSecondary,
                    borderRadius: 20,
                    fontSize: 16,
                    lineHeight: 22,
                    padding: 16,
                    backgroundColor: colors.surface,
                    color: colors.textPrimary,
                  }}
                  placeholderTextColor={colors.textSecondary}
                  placeholder="For example, I can deliver within 50 km of Jaipur and include installation."
                  multiline
                  maxLength={CAPABILITY_LIMIT}
                  value={prefs.capabilities}
                  onChangeText={(text) => update({ capabilities: text.slice(0, CAPABILITY_LIMIT) })}
                />
                <View style={{ flexDirection: 'row', justifyContent: 'space-between' }}>
                  <AppButton
                    kind="ghost"
                    label="Try example"
                    onPress={() => {
                      update({
                        capabilities:
                          'EMD ₹35,000 tak, average turnover 10 lakh hai aur 2 saal ka experience hai.',
                      });
                      setEmd('35000');
                      setTurnover('10');
                      setYears('2');
                    }}
                  />
                  <AppButton
                    kind="ghost"
                    label="Clear"
                    onPress={() => {
                      update({ capabilities: '' });
                      setEmd('');
                      setTurnover('');
                      setYears('');
                    }}
                  />
                </View>
              </>
            ) : null}
          </View>
          <Card style={{ gap: spacing.md, borderRadius: 22, borderWidth: 1 }}>
            <IllustratedHeading
              kind="limits"
              title="Your limits"
              subtitle="Leave a field blank to skip it."
            />
            <View
              style={{
                borderRadius: 20,
                backgroundColor: colors.primarySubtle,
                paddingHorizontal: 15,
              }}
            >
              {(
                [
                  ['emd-input', 'Max EMD (₹)', emd, setEmd, invalidEmd, '10,00,00,00,000'],
                  [
                    'turnover-input',
                    'Turnover (₹ lakh)',
                    turnover,
                    setTurnover,
                    invalidTurnover,
                    '1,00,00,000',
                  ],
                  ['experience-input', 'Experience (years)', years, setYears, invalidYears, '100'],
                ] as const
              ).map(([id, label, value, change, invalidValue, max]) => (
                <View key={id}>
                  <View
                    style={{
                      flexDirection: 'row',
                      alignItems: 'center',
                      minHeight: 54,
                      borderBottomWidth: id === 'experience-input' ? 0 : 1,
                      borderColor: colors.border,
                    }}
                  >
                    <AppText style={{ flex: 1, fontSize: 15 }}>{label}</AppText>
                    <TextInput
                      testID={id}
                      keyboardType="number-pad"
                      inputMode="numeric"
                      style={{
                        flex: 1,
                        minHeight: 50,
                        textAlign: 'right',
                        color: colors.primary,
                        fontWeight: '600',
                        fontSize: 16,
                      }}
                      accessibilityLabel={label}
                      placeholder="Add"
                      placeholderTextColor={colors.primary}
                      value={value}
                      onChangeText={change}
                    />
                  </View>
                  {invalidValue && (
                    <AppText tone="danger" accessibilityRole="alert">
                      Use a whole number from 0 to {max}.
                    </AppText>
                  )}
                </View>
              ))}
            </View>
          </Card>
          <Card style={{ gap: spacing.md, borderRadius: 22, borderWidth: 1 }}>
            <IllustratedHeading
              kind="eligibility"
              title="Exemptions"
              subtitle="We’ll check what each tender allows."
            />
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
          </Card>
          <Card style={{ gap: spacing.md }}>
            {!query ? (
              <Field
                testID="capabilities-input"
                label="What can you supply?"
                multiline
                maxLength={CAPABILITY_LIMIT}
                value={prefs.capabilities}
                onChangeText={(text) => update({ capabilities: text.slice(0, CAPABILITY_LIMIT) })}
              />
            ) : null}
            <View style={{ gap: spacing.sm }}>
              <IllustratedHeading kind="place" title="States you can serve" />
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
          {query ? (
            <View>
              <AppButton
                kind="ghost"
                icon="shield-checkmark-outline"
                label={showPrivacy ? 'Hide privacy details' : 'How your answers are used'}
                onPress={() => setShowPrivacy((v) => !v)}
              />
              {showPrivacy ? (
                <AppText variant="callout" tone="secondary">
                  When you start the check, Amazon Bedrock in the US processes your search, answers
                  and bid summaries to rank matches. Share only business details needed for the
                  search.
                </AppText>
              ) : null}
            </View>
          ) : null}
        </ScrollView>
        <View style={{ width: '100%', maxWidth: 760, alignSelf: 'center', padding: 14, gap: 6 }}>
          {error ? <Banner testID="prefs-error" tone="danger" message={error} /> : null}
          {started ? (
            <AppText variant="caption" tone="secondary">
              Document checks have started.
            </AppText>
          ) : null}
          <AppButton
            testID="prefs-submit"
            kind="primary"
            style={{ borderRadius: 18, minHeight: 56 }}
            icon={query ? 'document-text-outline' : 'save-outline'}
            label={
              query
                ? started
                  ? 'Continue PDF checks'
                  : single
                    ? 'Check this tender'
                    : 'Check PDFs & shortlist'
                : 'Save preferences'
            }
            busy={busy}
            disabled={disabled}
            onPress={() => {
              if (alertsAvailable && ask && !changedAlerts.current) setPrompt(true);
              else void submit();
            }}
          />
        </View>
      </KeyboardAvoidingView>
      {prompt ? (
        <Modal onRequestClose={() => setPrompt(false)} transparent visible animationType="slide">
          <View
            style={{ flex: 1, backgroundColor: productColors.shadow, justifyContent: 'flex-end' }}
          >
            <ScrollView
              style={{
                flexGrow: 0,
                maxHeight: '92%',
                width: '100%',
                maxWidth: 600,
                alignSelf: 'center',
                backgroundColor: colors.background,
                borderTopLeftRadius: 30,
                borderTopRightRadius: 30,
              }}
              contentContainerStyle={{ gap: 13, padding: 20, paddingBottom: 32 }}
            >
              <View
                style={{
                  flexDirection: 'row',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                }}
              >
                <AppText variant="headline">Tender alerts</AppText>
                <AppButton
                  icon="close"
                  kind="ghost"
                  label="Close"
                  onPress={() => setPrompt(false)}
                />
              </View>
              <View
                style={{
                  height: 160,
                  borderRadius: 22,
                  backgroundColor: productColors.startup,
                  alignItems: 'center',
                  justifyContent: 'center',
                }}
              >
                <Image
                  source={
                    picks.find((p) => p.name === query)?.image ??
                    require('../assets/supply/solar.webp')
                  }
                  resizeMode="contain"
                  style={{
                    position: 'absolute',
                    left: '6%',
                    width: '35%',
                    height: 120,
                    transform: [{ rotate: '-13deg' }],
                  }}
                />
                <Image
                  source={require('../assets/supply/lens.webp')}
                  resizeMode="contain"
                  style={{ position: 'absolute', right: '4%', width: '34%', height: 120 }}
                />
                <Image
                  source={require('../assets/supply/bell.webp')}
                  resizeMode="contain"
                  style={{ width: '50%', height: 147 }}
                />
              </View>
              <AppText
                style={{
                  fontWeight: '700',
                  fontSize: 28,
                  lineHeight: 30,
                  letterSpacing: -1.3,
                  textAlign: 'center',
                }}
              >
                Want to know when your shortlist is ready?
              </AppText>
              <AppText tone="secondary" style={{ textAlign: 'center' }}>
                Get an alert when your checks finish. Tap it to compare your matches.
              </AppText>
              <View
                style={{ backgroundColor: colors.surfaceSunken, padding: 14, borderRadius: 17 }}
              >
                <AppText variant="label">Tender checks ready</AppText>
                <AppText variant="caption" tone="secondary">
                  Open OnBusiness to compare your matches.
                </AppText>
              </View>
              <AppButton
                label="Notify me"
                icon="notifications-outline"
                style={{ borderRadius: 36, minHeight: 54 }}
                onPress={() => {
                  changedAlerts.current = true;
                  setAlerts(true);
                  setPrompt(false);
                  void submit(true);
                }}
              />
              <AppButton
                kind="ghost"
                label="Stay in the app"
                onPress={() => {
                  setPrompt(false);
                  void submit(false);
                }}
              />
            </ScrollView>
          </View>
        </Modal>
      ) : null}
    </SafeAreaView>
  );
}
