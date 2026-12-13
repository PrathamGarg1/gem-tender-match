import { useCallback } from 'react';
import { ScrollView, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { READ_STATUS_LABELS, TERMINAL_READ_STATUSES } from '@onbusiness/shared-types';
import { useAnalysis } from '../../src/analysis';
import { useApi } from '../../src/api';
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
import { tenderHref } from '../../src/format';
import { useTheme } from '../../src/theme';

export default function AnalysisScreen() {
  const api = useApi();
  const router = useRouter();
  const { spacing } = useTheme();
  const params = useLocalSearchParams<{ jobId: string }>();
  const jobId = decodeURIComponent(params.jobId ?? '');
  const state = useAnalysis(api, jobId);
  const openTender = useCallback((bid: string) => router.push(tenderHref(bid)), [router]);
  const { job, best, phase } = state;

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

  const batch = job ? job.candidates.filter((c) => c.in_current_batch) : [];
  const batchSize = job ? Math.max(1, job.batch_end - job.batch_start + 1) : 1;
  const doneInBatch = batch.filter((c) => TERMINAL_READ_STATUSES.has(c.state)).length;
  const working = phase === 'processing' || phase === 'ranking' || phase === 'loading';
  const recs = best?.best_three ?? [];

  return (
    <ScrollView
      testID="analysis-scroll"
      contentContainerStyle={{ padding: spacing.md, gap: spacing.md, paddingBottom: spacing.xxl }}
    >
      {state.query ? (
        <AppText variant="title" accessibilityRole="header">
          {`Best matches for "${state.query}"`}
        </AppText>
      ) : null}
      {state.offline ? (
        <Banner
          testID="analysis-offline"
          tone="caution"
          title="Waiting for connection"
          message="Your analysis keeps running on our server. We will refresh when you are back online."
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
        <Card>
          <AppText variant="headline" testID="progress-title">
            {phase === 'ranking'
              ? 'Ranking tenders for you'
              : `Reading tenders ${job.batch_start}-${job.batch_end} of up to ${job.max_candidates}`}
          </AppText>
          <ProgressBar
            value={doneInBatch / batchSize}
            label={`${doneInBatch} of ${batchSize} tenders read`}
          />
          <AppText variant="caption" tone="secondary">
            {`${doneInBatch} of ${batchSize} read. You can leave this screen; the analysis continues.`}
          </AppText>
          {batch
            .filter((c) => !TERMINAL_READ_STATUSES.has(c.state))
            .slice(0, 6)
            .map((c) => (
              <View
                key={c.bid_number}
                style={{ gap: spacing.xxs }}
                accessibilityLabel={`${c.title}: ${READ_STATUS_LABELS[c.state]}`}
              >
                <AppText variant="callout" numberOfLines={1}>
                  {c.title}
                </AppText>
                <StatusPill status={c.state} />
              </View>
            ))}
        </Card>
      ) : null}
      {phase === 'loading' && !job ? <Skeleton lines={5} testID="analysis-skeleton" /> : null}

      {best && best.status === 'expanding' ? (
        <Banner
          testID="expanding"
          tone="info"
          title="Looking further"
          message={`Fewer than three strong matches so far. Reading candidates ${best.next_batch_start ?? ''}-${best.next_batch_end ?? ''} next.`}
        />
      ) : null}

      {phase === 'complete' && recs.length === 0 ? (
        <Banner
          testID="no-matches"
          tone="info"
          title="No suitable tenders found"
          message={`We read ${best?.processed_candidates ?? 0} tenders and none passed your requirements. Try different preferences or a broader search.`}
        />
      ) : null}
      {recs.length > 0 ? (
        <SectionTitle>{phase === 'complete' ? 'Your best three' : 'Best so far'}</SectionTitle>
      ) : null}
      {recs.map((rec, i) => (
        <RecommendationCard key={rec.bid_number} rec={rec} rank={i + 1} onOpen={openTender} />
      ))}
      {phase === 'complete' ? (
        <AppText variant="caption" tone="secondary" testID="complete-note">
          {`Ranked from ${best?.processed_candidates ?? 0} tenders read in full.${best?.more_candidates_available ? ' More matches exist in the search results.' : ''} Scores reflect fit only; we never suggest a bid price.`}
        </AppText>
      ) : null}

      {job ? (
        <View style={{ gap: spacing.sm }}>
          <SectionTitle>All analysed tenders</SectionTitle>
          {job.candidates
            .filter((c) => c.state !== 'not_read')
            .map((c) => (
              <Card key={c.bid_number}>
                <AppText variant="callout" numberOfLines={2}>
                  {c.title}
                </AppText>
                <View
                  style={{
                    flexDirection: 'row',
                    justifyContent: 'space-between',
                    alignItems: 'center',
                  }}
                >
                  <StatusPill status={c.state} />
                  <AppButton kind="ghost" label="Detail" onPress={() => openTender(c.bid_number)} />
                </View>
              </Card>
            ))}
        </View>
      ) : null}
    </ScrollView>
  );
}
