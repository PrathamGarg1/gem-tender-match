import { useCallback, useEffect, useRef, useState } from 'react';
import { AdvancedSearch } from '../src/components/AdvancedSearch';
import { TenderArt } from '../src/components/TenderArt';
import { Rise } from '../src/components/Tour';
import Ionicons from '@expo/vector-icons/Ionicons';
import { RefreshControl, FlatList, View, Pressable } from 'react-native';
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
  const [closing, setClosing] = useState(false);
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
        data={
          closing
            ? [...candidates].sort((a, b) => (a.end_at ?? 'z').localeCompare(b.end_at ?? 'z'))
            : candidates
        }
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
            <Rise>
              <View style={{ flexDirection: 'row', alignItems: 'center', gap: 13 }}>
                <TenderArt title={query} kind="points" size={66} />
                <View style={{ flex: 1, gap: 4 }}>
                  <AppText
                    style={{ fontSize: 25, lineHeight: 30, letterSpacing: -1, fontWeight: '700' }}
                    accessibilityRole="header"
                  >
                    {valid ? query : 'Search tenders'}
                  </AppText>
                  {result && candidates.length ? (
                    <AppText variant="callout" tone="secondary" testID="results-count">
                      {candidates.length +
                        (candidates.length === 1 ? ' open tender' : ' open tenders')}
                    </AppText>
                  ) : null}
                </View>
              </View>
            </Rise>
            {candidates.length > 0 && (
              <View
                style={{
                  flexDirection: 'row',
                  borderRadius: 16,
                  backgroundColor: colors.primarySubtle,
                  padding: 4,
                  marginTop: 6,
                }}
              >
                {(['Best match', 'Closing soon'] as const).map((label, i) => {
                  const selected = closing === (i === 1);
                  return (
                    <Pressable
                      key={label}
                      accessibilityRole="button"
                      accessibilityLabel={label}
                      accessibilityState={{ selected }}
                      onPress={() => setClosing(i === 1)}
                      style={({ pressed }) => ({
                        flex: 1,
                        flexDirection: 'row',
                        alignItems: 'center',
                        justifyContent: 'center',
                        gap: 6,
                        minHeight: 46,
                        borderRadius: 13,
                        backgroundColor: selected ? colors.surface : 'transparent',
                        opacity: pressed ? 0.7 : 1,
                      })}
                    >
                      <Ionicons
                        name={i === 1 ? 'time-outline' : 'options-outline'}
                        size={17}
                        color={selected ? colors.primary : colors.onPrimarySubtle}
                      />
                      <AppText
                        variant="label"
                        style={{
                          flexShrink: 1,
                          color: selected ? colors.primary : colors.onPrimarySubtle,
                        }}
                      >
                        {label}
                      </AppText>
                    </Pressable>
                  );
                })}
              </View>
            )}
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
            width: '100%',
            maxWidth: 700,
            paddingHorizontal: 16,
            paddingVertical: 10,
            alignSelf: 'center',
            borderTopWidth: 1,
            borderColor: colors.border,
          }}
        >
          <AdvancedSearch disabled={loading || !!error || offline} onPress={personalize} />
        </View>
      ) : null}
    </SafeAreaView>
  );
}
