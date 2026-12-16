import { useCallback, useEffect, useRef, useState } from 'react';
import { RefreshControl, FlatList, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { SafeAreaView } from 'react-native-safe-area-context';
import { ApiClientError, type SearchResponse } from '@onbusiness/api-client';
import { friendlyError } from '@onbusiness/shared-types';
import { useApi } from '../src/api';
import { LifetimeOffer } from '../src/components/LifetimeOffer';
import { OfflineBanner } from '../src/components/OfflineBanner';
import { TenderRow } from '../src/components/TenderRow';
import { AppButton, AppText, Banner, Skeleton } from '../src/components/ui';
import { tenderHref } from '../src/format';
import { addRecentSearch } from '../src/storage';
import { useTheme } from '../src/theme';
import { useOpenListings } from '../src/useOpenListings';

export default function Results() {
  const api = useApi();
  const router = useRouter();
  const { colors, spacing } = useTheme();
  const params = useLocalSearchParams<{ q?: string }>();
  const query = typeof params.q === 'string' ? params.q.trim() : '';
  const valid = query.length >= 2 && query.length <= 200;
  const [result, setResult] = useState<SearchResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const generation = useRef(0);
  const run = useCallback(
    async (remember = true) => {
      if (!valid) {
        setLoading(false);
        return;
      }
      const id = ++generation.current;
      setLoading(true);
      setError(null);
      try {
        const response = await api.search({ query, limit: 50, start_analysis: false });
        if (id !== generation.current) return;
        setResult(response);
        // Storage problems must not hide successful results.
        if (remember && response.candidates.length)
          void addRecentSearch(query).catch(() => undefined);
      } catch (e) {
        if (id === generation.current)
          setError(friendlyError(e instanceof ApiClientError ? e.code : undefined));
      } finally {
        if (id === generation.current) setLoading(false);
      }
    },
    [api, query, valid],
  );

  useEffect(() => {
    setResult(null);
    setError(null);
    void run();
    return () => {
      generation.current++;
    };
  }, [run]);

  const openTender = useCallback((bid: string) => router.push(tenderHref(bid)), [router]);
  const refreshResults = useCallback(() => run(false), [run]);
  const { items: candidates, offline } = useOpenListings(
    result?.candidates ?? [],
    result?.catalog_version ?? null,
    loading || !valid,
    refreshResults,
  );
  const personalize = () => {
    if (!result || loading || error || offline) return;
    router.push({
      pathname: '/preferences',
      params: { q: query, v: String(result.catalog_version) },
    });
  };

  return (
    <SafeAreaView
      edges={['bottom', 'left', 'right']}
      style={{ flex: 1, backgroundColor: colors.background }}
    >
      <LifetimeOffer
        successfulQuery={
          valid && !loading && !error && !offline && candidates.length ? query : undefined
        }
      />
      <FlatList
        testID="results-list"
        data={candidates}
        keyExtractor={(c) => c.bid_number}
        renderItem={({ item, index }) => (
          <TenderRow tender={item} position={index + 1} onPress={openTender} showStatus />
        )}
        initialNumToRender={8}
        windowSize={7}
        refreshControl={
          <RefreshControl refreshing={loading && !!result} onRefresh={() => void run()} />
        }
        ListHeaderComponent={
          <View style={{ padding: spacing.md, gap: spacing.sm }}>
            <AppText variant="display" accessibilityRole="header">
              {valid ? query : 'Search tenders'}
            </AppText>
            {result && candidates.length ? (
              <AppText variant="callout" tone="secondary" testID="results-count">
                {candidates.length +
                  (candidates.length === 1 ? ' result' : ' results') +
                  ' ranked by title and category'}
              </AppText>
            ) : null}
            {offline && <OfflineBanner />}
            {error ? (
              <Banner
                tone="danger"
                message={error}
                action={{ label: 'Try again', onPress: () => void run() }}
              />
            ) : null}
          </View>
        }
        ListEmptyComponent={
          loading ? (
            <Skeleton lines={8} testID="results-skeleton" />
          ) : error ? undefined : (
            <View style={{ padding: spacing.md, gap: spacing.md }}>
              <AppText variant="headline">
                {valid
                  ? 'No open tenders matched.'
                  : 'Enter a search between 2 and 200 characters.'}
              </AppText>
              <AppText tone="secondary">
                Try a product name or a common abbreviation such as RO, AC or UPS.
              </AppText>
              <AppButton label="Back to search" onPress={() => router.replace('/')} />
            </View>
          )
        }
        contentContainerStyle={{
          paddingBottom: spacing.md,
          width: '100%',
          maxWidth: 840,
          alignSelf: 'center',
        }}
      />
      {candidates.length > 0 && valid ? (
        <View
          style={{
            backgroundColor: colors.surface,
            borderTopColor: colors.border,
            borderTopWidth: 1,
          }}
        >
          <View
            style={{
              paddingHorizontal: spacing.md,
              paddingVertical: 12,
              width: '100%',
              maxWidth: 840,
              alignSelf: 'center',
              gap: spacing.sm,
            }}
          >
            <AppText variant="caption" tone="secondary" style={{ textAlign: 'center' }}>
              Check technical disqualification risks, required documents and deposits.
            </AppText>
            <AppButton
              testID="find-best"
              icon="sparkles-outline"
              label="Get important points"
              accessibilityHint="Review your business details before starting the PDF checks"
              disabled={loading || !!error || offline}
              onPress={personalize}
            />
          </View>
        </View>
      ) : null}
    </SafeAreaView>
  );
}
