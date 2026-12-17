import { useCallback, useEffect, useRef, useState } from 'react';
import { openUrl } from '../../src/document';
import { SafeAreaView } from 'react-native-safe-area-context';
import { CheckIllustration, TenderArt } from '../../src/components/TenderArt';
import Ionicons from '@expo/vector-icons/Ionicons';
import { FlatList, View, Pressable } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import type { AnalysisCandidate } from '@onbusiness/api-client';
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

  const list = useRef<FlatList<AnalysisCandidate>>(null);
  const previousPhase = useRef(phase);
  useEffect(() => {
    // The shortlist replaces the progress header, even if the seller was reading further down.
    if (phase === 'complete' && previousPhase.current !== 'complete') {
      list.current?.scrollToOffset({ offset: 0, animated: false });
    }
    previousPhase.current = phase;
  }, [phase]);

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
  // The server marks additional batches as they start. Show all open candidates, including
  // those outside the active batch, without claiming their PDFs have already been checked.
  const available = job?.candidates.filter((c) => c.is_open !== false) ?? [];
  const title = phase === 'ranking' ? 'Comparing your preferences' : 'Checking bid documents';
  const header = (
    <View style={{ gap: spacing.md }}>
      {state.query ? (
        <View
          style={{
            flexDirection: 'row',
            alignItems: 'center',
            gap: 10,
            backgroundColor: colors.primarySubtle,
            borderRadius: 22,
            padding: 16,
          }}
        >
          <View style={{ flex: 1, gap: 5 }}>
            <AppText variant="label" tone="accent" numberOfLines={2}>
              {state.query}
            </AppText>
            {phase === 'complete' && best ? (
              <>
                <AppText
                  accessibilityRole="header"
                  style={{ fontSize: 25, lineHeight: 29, fontWeight: '700', letterSpacing: -0.85 }}
                >
                  {recs.length
                    ? rulesOnly
                      ? 'Search matches'
                      : 'Your best matches'
                    : 'Checks complete'}
                </AppText>
                <AppText variant="callout" tone="secondary">
                  {best.processed_candidates === 1
                    ? recs.length
                      ? '1 tender shortlisted'
                      : '1 tender checked'
                    : recs.length + ' shortlisted from ' + best.processed_candidates + ' tenders'}
                </AppText>
              </>
            ) : working ? (
              <AppText
                variant="headline"
                accessibilityRole="header"
                accessibilityLiveRegion="polite"
                testID="progress-title"
              >
                {title}
              </AppText>
            ) : null}
          </View>
          <CheckIllustration size={76} />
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
        <View style={{ gap: 10 }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
            <AppText variant="label" style={{ flex: 1 }}>
              {phase === 'ranking' ? 'Ranking matches' : 'PDF checks'}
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
              : 'Open any tender while we check the PDFs.'}
          </AppText>
          {config.pushAvailable && phase === 'processing' ? <AlertStatus jobId={jobId} /> : null}
        </View>
      ) : null}
      {phase === 'loading' && !job ? <Skeleton lines={5} testID="analysis-skeleton" /> : null}
      {working && best?.status === 'expanding' ? (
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
      {phase === 'complete' && recs.length && (rulesOnly || !state.query) ? (
        <SectionTitle>
          {rulesOnly ? 'Matches by search relevance' : 'Your best matches'}
        </SectionTitle>
      ) : null}
      {rulesOnly && recs.length ? (
        <AppText testID="ranking-method" variant="callout" tone="secondary">
          AI ranking is unavailable. We applied your eligibility limits to the available facts and
          kept the search order.
        </AppText>
      ) : null}
      {phase === 'complete' &&
        recs.map((rec, i) => (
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
      {available.length ? (
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
          <AppText
            variant="title"
            accessibilityRole="header"
            testID="all-tenders"
            style={{ flex: 1, fontWeight: '700', letterSpacing: -0.5 }}
          >
            {available.length === 1 ? '1 tender' : 'All ' + available.length + ' tenders'}
          </AppText>
          {working ? (
            <AppText tone="accent" variant="caption" accessibilityLiveRegion="polite">
              Updating live
            </AppText>
          ) : null}
        </View>
      ) : null}
    </View>
  );
  return (
    <SafeAreaView style={{ flex: 1 }} edges={['bottom', 'left', 'right']}>
      <FlatList
        ref={list}
        testID="analysis-scroll"
        contentContainerStyle={{
          padding: spacing.md,
          gap: 12,
          paddingBottom: spacing.xxl,
          width: '100%',
          maxWidth: 760,
          alignSelf: 'center',
        }}
        data={available}
        keyExtractor={(item) => item.bid_number}
        ListHeaderComponent={header}
        renderItem={({ item }) => (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={'Open ' + item.title}
            onPress={() => openTender(item.bid_number)}
            style={({ pressed }) => ({ opacity: pressed ? 0.7 : 1 })}
          >
            <Card
              style={{
                flexDirection: 'row',
                alignItems: 'center',
                borderRadius: 18,
                borderWidth: 1,
                gap: 12,
                padding: 13,
              }}
            >
              <TenderArt title={item.title} size={48} />
              <View style={{ flex: 1, gap: 5 }}>
                <AppText variant="caption" tone="secondary">
                  {item.bid_number}
                </AppText>
                <AppText variant="headline" numberOfLines={2}>
                  {item.title}
                </AppText>
                {working &&
                best?.status === 'expanding' &&
                recs[0]?.bid_number === item.bid_number &&
                !rulesOnly ? (
                  <AppText variant="label" tone="accent">
                    Best so far
                  </AppText>
                ) : null}
                {item.state !== 'incomplete' && item.state !== 'failed' ? (
                  <StatusPill status={item.state} />
                ) : null}
              </View>
              <Ionicons name="chevron-forward" color={colors.primary} size={19} />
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
