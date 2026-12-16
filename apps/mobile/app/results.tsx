import { useCallback, useEffect, useRef, useState } from 'react';
import { picks } from '../src/products';
import { Rise } from '../src/components/Tour';
import Ionicons from '@expo/vector-icons/Ionicons';
import { RefreshControl, FlatList, View, Image, Pressable } from 'react-native';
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
  const pic = picks.find((p) => p.name.toLowerCase() === query.toLowerCase());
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
                <Image
                  source={pic?.image ?? require('../assets/supply/cert.webp')}
                  resizeMode="contain"
                  style={{
                    width: 74,
                    height: 74,
                    backgroundColor: pic?.color ?? colors.primarySubtle,
                    borderRadius: 18,
                  }}
                />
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
                        (candidates.length === 1 ? ' result' : ' results') +
                        ' ranked by title and category'}
                    </AppText>
                  ) : null}
                </View>
              </View>
            </Rise>
            {candidates.length > 0 && (
              <View style={{ flexDirection: 'row', alignItems: 'center' }}>
                <AppText variant="headline" style={{ flex: 1 }}>
                  {candidates.length} {candidates.length === 1 ? 'tender' : 'tenders'}
                </AppText>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel="Change sort order"
                  onPress={() => setClosing((x) => !x)}
                  style={{ minHeight: 45, justifyContent: 'center' }}
                >
                  <AppText variant="label" tone="accent">
                    {closing ? 'Closing soon' : 'Featured'} ⇅
                  </AppText>
                </Pressable>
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
        <Pressable
          accessibilityRole="button"
          testID="find-best"
          accessibilityLabel="Get important points"
          accessibilityHint="Review your details before starting document checks"
          disabled={loading || !!error || offline}
          accessibilityState={{ disabled: loading || !!error || offline }}
          onPress={personalize}
          style={({ pressed }) => ({
            backgroundColor: colors.brand,
            alignSelf: 'center',
            width: '92%',
            maxWidth: 630,
            flexDirection: 'row',
            alignItems: 'center',
            gap: 9,
            borderRadius: 23,
            padding: 13,
            marginVertical: 9,
            opacity: loading || error || offline ? 0.55 : pressed ? 0.8 : 1,
          })}
        >
          <Image
            source={require('../assets/supply/lens.webp')}
            resizeMode="contain"
            style={{ width: 53, height: 55 }}
          />
          <View style={{ flex: 1, gap: 3 }}>
            <AppText variant="headline" style={{ color: colors.onBrand, letterSpacing: -0.4 }}>
              Get important points
            </AppText>
            <AppText variant="caption" style={{ color: colors.onBrandMuted }}>
              Technical risks &amp; PDF evidence
            </AppText>
          </View>
          <Ionicons name="arrow-forward-circle" size={36} color={colors.onBrandMuted} />
        </Pressable>
      ) : null}
    </SafeAreaView>
  );
}
