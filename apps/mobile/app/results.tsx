import { useCallback, useEffect, useState } from 'react';
import { FlatList, View } from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { SafeAreaView } from 'react-native-safe-area-context';
import { ApiClientError, type SearchResponse } from '@onbusiness/api-client';
import { friendlyError } from '@onbusiness/shared-types';
import { useApi } from '../src/api';
import { OfflineBanner } from '../src/components/OfflineBanner';
import { TenderRow } from '../src/components/TenderRow';
import { AppButton, AppText, Banner, Skeleton } from '../src/components/ui';
import { tenderHref } from '../src/format';
import { addRecentSearch } from '../src/storage';
import { useTheme } from '../src/theme';

export default function Results() {
  const api = useApi();
  const router = useRouter();
  const { colors, spacing } = useTheme();
  const params = useLocalSearchParams<{ q?: string }>();
  const query = (params.q ?? '').trim();
  const [result, setResult] = useState<SearchResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const run = useCallback(async () => {
    if (query.length < 2) return;
    setLoading(true);
    setError(null);
    try {
      setResult(await api.search({ query, limit: 50, start_analysis: false }));
      await addRecentSearch(query);
    } catch (e) {
      setError(friendlyError(e instanceof ApiClientError ? e.code : undefined));
    } finally {
      setLoading(false);
    }
  }, [api, query]);

  useEffect(() => {
    void run();
  }, [run]);

  const openTender = useCallback((bid: string) => router.push(tenderHref(bid)), [router]);
  const candidates = result?.candidates ?? [];

  return (
    <SafeAreaView
      edges={['bottom', 'left', 'right']}
      style={{ flex: 1, backgroundColor: colors.background }}
    >
      <FlatList
        testID="results-list"
        data={candidates}
        keyExtractor={(c) => c.bid_number}
        renderItem={({ item }) => <TenderRow tender={item} onPress={openTender} showStatus />}
        initialNumToRender={12}
        windowSize={7}
        ListHeaderComponent={
          <View style={{ padding: spacing.md, gap: spacing.sm }}>
            <AppText variant="title" accessibilityRole="header">
              {`Results for "${query}"`}
            </AppText>
            {result ? (
              <AppText variant="caption" tone="secondary" testID="results-count">
                {`Top ${candidates.length} title and category matches. Documents have not been read yet.`}
              </AppText>
            ) : null}
            <OfflineBanner />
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
            <View style={{ padding: spacing.md, gap: spacing.sm }}>
              <AppText>No open tenders matched.</AppText>
              <AppText tone="secondary" variant="callout">
                Try a shorter product name or a common abbreviation such as RO, AC or UPS.
              </AppText>
            </View>
          )
        }
        contentContainerStyle={{ paddingBottom: spacing.xxl * 2 }}
      />
      {candidates.length > 0 ? (
        <View
          style={{
            padding: spacing.md,
            backgroundColor: colors.surface,
            borderTopColor: colors.border,
            borderTopWidth: 1,
          }}
        >
          <AppButton
            testID="find-best"
            kind="positive"
            icon="sparkles-outline"
            label="Find my best 3 matches"
            accessibilityHint="Opens your preferences, then reads the top tenders"
            onPress={() => router.push({ pathname: '/preferences', params: { q: query } })}
          />
        </View>
      ) : null}
    </SafeAreaView>
  );
}
