import { useEffect, useMemo, useRef, useState } from 'react';
import { KeyboardAvoidingView, Platform, ScrollView, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import * as Crypto from 'expo-crypto';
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
import { loadPreferences, saveJob, savePreferences } from '../src/storage';
import { useTheme } from '../src/theme';

const CAPABILITY_LIMIT = 300;

function numberText(value: number | null): string {
  return value === null ? '' : String(value);
}

export default function Preferences() {
  const api = useApi();
  const router = useRouter();
  const { spacing } = useTheme();
  const params = useLocalSearchParams<{ q?: string }>();
  const query = (params.q ?? '').trim();
  const [prefs, setPrefs] = useState<LocalSellerPreferences | null>(null);
  const [emdText, setEmdText] = useState('');
  const [turnoverText, setTurnoverText] = useState('');
  const [experienceText, setExperienceText] = useState('');
  const [showAllStates, setShowAllStates] = useState(false);
  const [advanced, setAdvanced] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const idempotencyKey = useRef<string>(Crypto.randomUUID());

  useEffect(() => {
    void loadPreferences().then((p) => {
      setPrefs(p);
      setEmdText(numberText(p.max_emd_inr));
      setTurnoverText(numberText(p.turnover_lakh));
      setExperienceText(numberText(p.experience_years));
      setAdvanced(p.turnover_lakh !== null || p.experience_years !== null);
    });
  }, []);

  const visibleStates = useMemo(() => {
    if (!prefs) return [];
    if (showAllStates) return INDIAN_STATES_AND_UTS;
    const selected = new Set(prefs.service_states);
    return INDIAN_STATES_AND_UTS.filter((s, i) => selected.has(s) || i < 8);
  }, [prefs, showAllStates]);

  if (!prefs) return <Skeleton lines={6} testID="prefs-skeleton" />;

  const update = (patch: Partial<LocalSellerPreferences>) => setPrefs({ ...prefs, ...patch });
  const toggleState = (state: string) =>
    update({
      service_states: prefs.service_states.includes(state)
        ? prefs.service_states.filter((s) => s !== state)
        : [...prefs.service_states, state],
    });

  const collect = (): LocalSellerPreferences => ({
    ...EMPTY_PREFERENCES,
    ...prefs,
    capabilities: prefs.capabilities.slice(0, CAPABILITY_LIMIT),
    max_emd_inr: parseWholeNumber(emdText),
    turnover_lakh: advanced ? parseWholeNumber(turnoverText) : null,
    experience_years: advanced ? parseWholeNumber(experienceText) : null,
  });

  const submit = async () => {
    setBusy(true);
    setError(null);
    const final = collect();
    try {
      await savePreferences(final);
      if (!query) {
        router.back();
        return;
      }
      const response = await api.search(
        { query, limit: 50, start_analysis: true },
        idempotencyKey.current,
      );
      const job = response.analysis_job;
      if (!job) {
        setError('Analysis could not be started. Please try again.');
        return;
      }
      await saveJob({
        jobId: job.job_id,
        token: job.job_token,
        query,
        createdAt: new Date().toISOString(),
        expiresAt: new Date(Date.now() + 24 * 3600 * 1000).toISOString(),
      });
      router.replace(`/analysis/${encodeURIComponent(job.job_id)}`);
      void registerForJobNotifications(api, job.job_id, job.job_token, { prompt: true });
    } catch (e) {
      const err = e instanceof ApiClientError ? e : null;
      const wait = err?.retryAfterSeconds
        ? ` (try again in about ${Math.ceil(err.retryAfterSeconds / 60)} min)`
        : '';
      setError(`${friendlyError(err?.code)}${err?.status === 429 ? wait : ''}`);
      if (err && err.code !== 'idempotency_in_progress')
        idempotencyKey.current = Crypto.randomUUID();
    } finally {
      setBusy(false);
    }
  };

  const emdInvalid = emdText.trim() !== '' && parseWholeNumber(emdText) === null;

  return (
    <KeyboardAvoidingView
      behavior={Platform.OS === 'ios' ? 'padding' : undefined}
      style={{ flex: 1 }}
    >
      <ScrollView
        testID="prefs-scroll"
        contentContainerStyle={{ padding: spacing.md, gap: spacing.lg, paddingBottom: spacing.xxl }}
        keyboardShouldPersistTaps="handled"
      >
        <Banner
          tone="info"
          title="Stays on your phone"
          message="These answers are saved only on this device. When you ask for matches they are sent once, over an encrypted connection, to Amazon Bedrock in the United States (us-east-1) to rank tenders, and are not saved by us. Do not enter personal information, names, phone numbers, email addresses or confidential customer details."
        />

        <View style={{ gap: spacing.sm }}>
          <AppText variant="label">States you can serve</AppText>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm }}>
            {visibleStates.map((s) => (
              <Chip
                key={s}
                label={s}
                selected={prefs.service_states.includes(s)}
                onPress={() => toggleState(s)}
              />
            ))}
          </View>
          <AppButton
            kind="ghost"
            label={showAllStates ? 'Show fewer states' : 'Show all states and union territories'}
            onPress={() => setShowAllStates(!showAllStates)}
          />
        </View>

        <Field
          testID="capabilities-input"
          label="What you can supply or do"
          help="One or two lines, for example: RO plants up to 2000 LPH with installation."
          value={prefs.capabilities}
          onChangeText={(text) => update({ capabilities: text.slice(0, CAPABILITY_LIMIT) })}
          maxLength={CAPABILITY_LIMIT}
          multiline
        />

        <Field
          testID="emd-input"
          label="Maximum EMD you can pay (₹)"
          help="Leave blank if you have no limit."
          value={emdText}
          onChangeText={setEmdText}
          keyboardType="number-pad"
          inputMode="numeric"
        />
        {emdInvalid ? (
          <Banner tone="caution" message="Enter the EMD as a whole number of rupees." />
        ) : null}

        <TriChoice
          testID="startup"
          label="DPIIT-recognised startup?"
          value={prefs.dpiit_startup}
          onChange={(v) => update({ dpiit_startup: v })}
        />
        <TriChoice
          testID="mse"
          label="Registered MSE?"
          value={prefs.mse}
          onChange={(v) => update({ mse: v })}
        />

        <Card>
          <AppButton
            kind="ghost"
            icon={advanced ? 'chevron-up' : 'chevron-down'}
            label={
              advanced ? 'Hide turnover and experience' : 'Add turnover and experience (optional)'
            }
            onPress={() => setAdvanced(!advanced)}
          />
          {advanced ? (
            <View style={{ gap: spacing.md }}>
              <Field
                testID="turnover-input"
                label="Average annual turnover (₹ lakh)"
                value={turnoverText}
                onChangeText={setTurnoverText}
                keyboardType="number-pad"
                inputMode="numeric"
              />
              <Field
                testID="experience-input"
                label="Years of experience"
                value={experienceText}
                onChangeText={setExperienceText}
                keyboardType="number-pad"
                inputMode="numeric"
              />
            </View>
          ) : null}
        </Card>

        {error ? <Banner testID="prefs-error" tone="danger" message={error} /> : null}

        <AppButton
          testID="prefs-submit"
          kind="positive"
          icon={query ? 'sparkles-outline' : 'save-outline'}
          label={query ? 'Save and find my best matches' : 'Save preferences'}
          busy={busy}
          disabled={emdInvalid}
          onPress={() => void submit()}
        />
      </ScrollView>
    </KeyboardAvoidingView>
  );
}
