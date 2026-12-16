import { useCallback, useEffect, useState } from 'react';
import { openUrl } from '../../src/document';
import { SafeAreaView } from 'react-native-safe-area-context';
import { picks } from '../../src/products';
import { Image, FlatList, View, Pressable, ActivityIndicator } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { TERMINAL_READ_STATUSES } from '@onbusiness/shared-types';
import { useAnalysis } from '../../src/analysis';
import { useApi } from '../../src/api';
import { config } from '../../src/config';
import { onPushStateChange } from '../../src/notifications';
import { loadJob, type StoredJob } from '../../src/storage';
import { RecommendationCard } from '../../src/components/RecommendationCard';
import { StatusPill } from '../../src/components/StatusPill';
import {
  AppButton,
  AppText,
  Banner,
  Card,
  ProgressBar,
  SectionTitle,
  Skeleton,
} from '../../src/components/ui';
import { decodeBid, tenderHref } from '../../src/format';
import { useTheme } from '../../src/theme';

function AlertStatus({ jobId }: { jobId: string }) {
  const [state, setState] = useState<StoredJob['notificationStatus']>();
  const router = useRouter();
  useEffect(() => {
    let revision = 0;
    const refresh = () => {
      const current = ++revision;
      void loadJob(jobId)
        .then((job) => {
          if (current === revision)
            setState(job?.notificationsDisabled ? undefined : job?.notificationStatus);
        })
        .catch(() => undefined);
    };
    refresh();
    const unsubscribe = onPushStateChange(refresh);
    return () => {
      revision++;
      unsubscribe();
    };
  }, [jobId]);
  if (state === 'registered') {
    return (
      <AppText variant="callout" tone="accent" testID="alert-active">
        We’ll notify you when the checks are ready.
      </AppText>
    );
  }
  if (state === 'failed' || state === 'denied') {
    return (
      <AppButton
        kind="ghost"
        label={
          state === 'denied'
            ? 'Alerts off · Manage notifications'
            : 'Alerts unavailable · Retry in Settings'
        }
        icon="notifications-off-outline"
        onPress={() => router.push('/settings')}
      />
    );
  }
  return null;
}

export default function AnalysisScreen() {
  const api = useApi();
  const router = useRouter();
  const { spacing, colors } = useTheme();
  const [expanded, setExpanded] = useState(false);
  const params = useLocalSearchParams<{ jobId: string }>();
  const jobId = decodeBid(params.jobId);
  const state = useAnalysis(api, jobId);
  const [emdLimit, setEmdLimit] = useState<number | null>(null);
  useEffect(() => {
    let active = true;
    setEmdLimit(null);
    void loadJob(jobId)
      .then((data) => {
        if (active) setEmdLimit(data?.preferences?.max_emd_inr ?? null);
      })
      .catch(() => undefined);
    return () => {
      active = false;
    };
  }, [jobId, state.phase]);
  const openTender = useCallback((bid: string) => router.push(tenderHref(bid)), [router]);
  const { job, best, phase } = state;

  if (phase === 'preferences') {
    return (
      <View style={{ padding: spacing.md, gap: spacing.md }}>
        <AppText variant="headline">{state.query}</AppText>
        <AppText>Review your optional answers before comparing tenders.</AppText>
        <AppButton
          label="Finish preferences"
          onPress={() =>
            router.replace({ pathname: '/preferences', params: { q: state.query ?? '' } })
          }
        />
      </View>
    );
  }

  if (phase === 'token_missing') {
    return (
      <View style={{ padding: spacing.md, gap: spacing.md }}>
        <Banner
          testID="token-missing"
          tone="caution"
          title="This analysis is not on this device"
          message="The private key for this analysis is stored only on the phone that started it. It may have been cleared from this device, or the link was opened elsewhere. Run the search again to start a new analysis."
        />
        <AppButton label="Back to search" onPress={() => router.replace('/')} />
      </View>
    );
  }

  if (phase === 'expired') {
    return (
      <View style={{ padding: spacing.md, gap: spacing.md }}>
        <Banner
          testID="job-expired"
          tone="info"
          title="Analysis expired"
          message={state.error?.message ?? ''}
        />
        <AppButton
          label="Search again"
          onPress={() =>
            state.query
              ? router.replace({ pathname: '/results', params: { q: state.query } })
              : router.replace('/')
          }
        />
      </View>
    );
  }

  const batch = job?.candidates.filter((c) => c.in_current_batch && c.is_open !== false) ?? [];
  const total = batch.length;
  const done = batch.filter((c) => TERMINAL_READ_STATUSES.has(c.state)).length;
  const recs = best?.recommendations ?? best?.best_three ?? [];
  const rulesOnly = best?.ranking_method === 'rules';
  const working = phase === 'processing' || phase === 'ranking' || phase === 'loading';
  const checked =
    job?.candidates.filter((c) => c.state !== 'not_read' && c.is_open !== false) ?? [];
  const title = phase === 'ranking' ? 'Comparing your preferences' : 'Checking bid documents';
  const current = batch
    .filter((c) => !TERMINAL_READ_STATUSES.has(c.state) && c.state !== 'queued')
    .slice(0, 3);

  const header = (
    <View style={{ gap: spacing.md }}>
      {state.query ? (
        <View style={{ flexDirection: 'row', alignItems: 'center' }}>
          <View style={{ flex: 1, gap: spacing.xs }}>
            <AppText
              style={{ fontSize: 29, lineHeight: 33, fontWeight: '700', letterSpacing: -1.3 }}
              accessibilityRole="header"
            >
              {phase === 'complete' && recs.length && !rulesOnly
                ? recs.length + ' worth a look'
                : state.query}
            </AppText>
            <AppText variant="callout" tone="secondary">
              {phase === 'complete'
                ? best?.processed_candidates === 1
                  ? recs.length
                    ? '1 tender shortlisted'
                    : '1 tender checked'
                  : recs.length + ' shortlisted from ' + best?.processed_candidates + ' tenders'
                : 'Personalised tender analysis'}
            </AppText>
            {phase === 'complete' && recs.length && !rulesOnly ? (
              <AppText tone="secondary">{state.query}</AppText>
            ) : null}
          </View>
          <Image
            resizeMode="contain"
            source={
              picks.find((p) => p.name.toLowerCase() === state.query?.toLowerCase())?.image ??
              require('../../assets/supply/lens.webp')
            }
            style={{ width: 90, height: 90 }}
          />
        </View>
      ) : null}
      {state.offline && phase === 'complete' ? (
        <Banner
          tone="info"
          title="Saved matches"
          message="We could not verify the current bid status. Check again before bidding."
          action={{ label: 'Check again', onPress: state.retry }}
        />
      ) : null}
      {state.shortlistChanged ? (
        <Banner
          tone="info"
          title="Your shortlist has changed"
          message="We removed bids that closed or changed since your analysis."
          action={{
            label: 'Search again',
            onPress: () =>
              router.replace({ pathname: '/results', params: { q: state.query ?? '' } }),
          }}
        />
      ) : null}
      {state.offline && phase !== 'complete' ? (
        <Banner
          testID="analysis-offline"
          tone="caution"
          title="Waiting for connection"
          message="Document checks continue on the server. We will reconnect automatically."
        />
      ) : null}
      {state.error && phase === 'error' ? (
        <Banner
          testID="analysis-error"
          tone="danger"
          message={state.error.message}
          action={state.error.retryable ? { label: 'Try again', onPress: state.retry } : undefined}
        />
      ) : null}
      {working && job ? (
        <Card style={{ gap: spacing.md }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: spacing.sm }}>
            <ActivityIndicator color={colors.primary} />
            <AppText
              variant="headline"
              style={{ flex: 1 }}
              testID="progress-title"
              accessibilityLiveRegion="polite"
            >
              {title}
            </AppText>
            <AppText variant="label" tone="accent">
              {done + ' / ' + total}
            </AppText>
          </View>
          <ProgressBar
            value={total ? done / total : 0}
            label={done + ' of ' + total + (total === 1 ? ' tender checked' : ' tenders checked')}
          />
          <AppText variant="callout" tone="secondary">
            {phase === 'ranking'
              ? 'Selecting up to five matches for your business.'
              : 'You can leave this screen. Reopen your analysis from the home page.'}
          </AppText>
          {config.pushAvailable && phase === 'processing' ? <AlertStatus jobId={jobId} /> : null}
          {current.map((c) => (
            <View key={c.bid_number} style={{ gap: spacing.xs }}>
              <AppText variant="callout" numberOfLines={1}>
                {c.title}
              </AppText>
              <StatusPill status={c.state} />
            </View>
          ))}
        </Card>
      ) : null}
      {phase === 'loading' && !job ? <Skeleton lines={5} testID="analysis-skeleton" /> : null}
      {best?.status === 'expanding' ? (
        <Banner
          testID="expanding"
          tone="info"
          title="Looking further"
          message={
            'Reading candidates ' + best.next_batch_start + '-' + best.next_batch_end + ' next.'
          }
        />
      ) : null}
      {phase === 'complete' && !state.shortlistChanged && !recs.length ? (
        <Banner
          testID="no-matches"
          tone="info"
          title="No suitable tenders found"
          message="Try a broader search or review your limits."
          action={{ label: 'Back to search', onPress: () => router.replace('/') }}
        />
      ) : null}
      {recs.length ? (
        <SectionTitle>
          {phase === 'complete'
            ? rulesOnly
              ? 'Matches by search relevance'
              : 'Your best matches'
            : 'Best so far'}
        </SectionTitle>
      ) : null}
      {rulesOnly && recs.length ? (
        <AppText testID="ranking-method" variant="callout" tone="secondary">
          AI ranking is unavailable. We applied your eligibility limits to the available facts and
          kept the search order.
        </AppText>
      ) : null}
      {recs.map((rec, i) => (
        <RecommendationCard
          key={rec.bid_number}
          rec={rec}
          rank={i + 1}
          limit={emdLimit}
          rulesOnly={rulesOnly}
          onOpen={openTender}
        />
      ))}
      {phase === 'complete' && recs.length ? (
        <AppText variant="caption" tone="secondary" testID="complete-note">
          Verify eligibility in the original documents before bidding. We never suggest a bid price.
        </AppText>
      ) : null}
      {checked.length ? (
        <AppButton
          kind="secondary"
          icon={expanded ? 'chevron-up' : 'chevron-down'}
          label={
            checked.length === 1
              ? expanded
                ? 'Hide tender'
                : 'View tender'
              : expanded
                ? 'Hide all tenders'
                : 'View all ' + checked.length + ' tenders'
          }
          onPress={() => setExpanded(!expanded)}
        />
      ) : null}
    </View>
  );
  return (
    <SafeAreaView style={{ flex: 1 }} edges={['bottom', 'left', 'right']}>
      <FlatList
        testID="analysis-scroll"
        contentContainerStyle={{
          padding: spacing.md,
          gap: 12,
          paddingBottom: spacing.xxl,
          width: '100%',
          maxWidth: 760,
          alignSelf: 'center',
        }}
        data={expanded ? checked : []}
        keyExtractor={(item) => item.bid_number}
        ListHeaderComponent={header}
        renderItem={({ item }) => (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={'Open ' + item.title}
            onPress={() => openTender(item.bid_number)}
            style={({ pressed }) => ({ opacity: pressed ? 0.7 : 1 })}
          >
            <Card>
              <AppText variant="caption" tone="accent">
                {item.bid_number}
              </AppText>
              <AppText variant="headline" numberOfLines={2}>
                {item.title}
              </AppText>
              {item.state !== 'incomplete' && item.state !== 'failed' ? (
                <StatusPill status={item.state} />
              ) : null}
            </Card>
          </Pressable>
        )}
      />
      {phase === 'complete' && recs[0] ? (
        <View
          style={{
            paddingVertical: 8,
            paddingHorizontal: 18,
            width: '100%',
            maxWidth: 760,
            alignSelf: 'center',
          }}
        >
          <AppButton
            label="Open top bid PDF"
            kind="ink"
            icon="open-outline"
            onPress={() => {
              const bid = recs[0]!.bid_number;
              void api
                .tender(bid)
                .then((x) => (x.main_pdf_url ? openUrl(x.main_pdf_url) : openTender(bid)))
                .catch(() => openTender(bid));
            }}
          />
        </View>
      ) : null}
    </SafeAreaView>
  );
}
