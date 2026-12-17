import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AppState,
  FlatList,
  Pressable,
  RefreshControl,
  ScrollView,
  TextInput,
  View,
} from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import { SafeAreaView } from 'react-native-safe-area-context';
import { StatusBar } from 'expo-status-bar';
import Ionicons from '@expo/vector-icons/Ionicons';
import { ApiClientError, type TenderSummary } from '@onbusiness/api-client';
import { friendlyError, type LocalSellerPreferences } from '@onbusiness/shared-types';
import { useApi } from '../src/api';
import { Counts, Collections } from '../src/components/Tour';
import { Library, TabBar, type Tab } from '../src/components/Library';
import { SellerBrand } from '../src/components/SellerBrand';
import { picks } from '../src/products';
import { LifetimeOffer } from '../src/components/LifetimeOffer';
import { OfflineBanner } from '../src/components/OfflineBanner';
import { TenderRow } from '../src/components/TenderRow';
import { AppButton, AppText, Banner, Skeleton } from '../src/components/ui';
import { relativeCatalogTime, tenderHref } from '../src/format';
import { SupplySetup, ProductTile } from '../src/components/SupplySetup';
import {
  loadSupplies,
  loadPreferences,
  latestJob,
  loadRecentSearches,
  type StoredJob,
} from '../src/storage';
import { useTheme } from '../src/theme';
import { useOpenListings } from '../src/useOpenListings';

type Order = 'closing_soon' | 'newest';
const EXAMPLES = picks.slice(0, 9).map((product) => product.name);

export default function Home() {
  const api = useApi();
  const router = useRouter();
  const { colors, spacing, radius, type, dark } = useTheme();
  const [tab, setTab] = useState<Tab>('Search');
  const [counts, setCounts] = useState<Record<string, number>>({});
  const feed = useRef<FlatList<TenderSummary>>(null);
  const [setup, setSetup] = useState<{
    existing: string[] | null;
    profile: LocalSellerPreferences;
  } | null>(null);
  const [products, setProducts] = useState<string[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [profileError, setProfileError] = useState(false);
  const firstVisit = useRef(true);
  const openSetup = async () => {
    try {
      const [existing, profile] = await Promise.all([loadSupplies(), loadPreferences()]);
      setProfileError(false);
      setSetup({ existing: existing ?? [], profile });
    } catch {
      setProfileError(true);
    }
  };
  const [query, setQuery] = useState('');
  const searchField = useRef<React.ComponentRef<typeof TextInput>>(null);
  const [promptQuery, setPromptQuery] = useState(false);
  const [recent, setRecent] = useState<string[]>([]);
  const [resumable, setResumable] = useState<StoredJob | null>(null);
  const [order, setOrder] = useState<Order>('closing_soon');
  const [items, setItems] = useState<TenderSummary[]>([]);
  const [refreshedAt, setRefreshedAt] = useState<string | null>(null);
  const [phase, setPhase] = useState<'loading' | 'refresh' | 'more' | 'idle'>('loading');
  const [error, setError] = useState<string | null>(null);
  const cursor = useRef<{ value: string; version: number } | null>(null);
  const [version, setVersion] = useState<number | null>(null);
  const request = useRef(0);
  const pending = useRef(false);
  const [focused, setFocused] = useState(false);

  const load = useCallback(
    async (mode: 'loading' | 'refresh' | 'more') => {
      const more = mode === 'more';
      if (more && (!cursor.current || pending.current)) return;
      const identity = ++request.current;
      pending.current = true;
      setError(null);
      setPhase(mode);
      if (mode === 'loading') {
        setItems([]);
        setVersion(null);
        setRefreshedAt(null);
        cursor.current = null;
      }
      const params = { limit: 30, sort: order };
      try {
        const next = more ? cursor.current : null;
        let page = await api.feed({ ...params, cursor: next?.value ?? null });
        if (identity !== request.current) return;
        // Never mix pages from different catalog versions after an admin refresh.
        const append = more && next?.version === page.catalog_version;
        if (more && !append) page = await api.feed({ ...params, cursor: null });
        if (identity !== request.current) return;
        setItems((prev) =>
          Array.from(
            new Map(
              [...(append ? prev : []), ...page.items].map((t) => [t.bid_number, t]),
            ).values(),
          ),
        );
        if (page.product_counts) setCounts(page.product_counts);
        setVersion(page.catalog_version);
        cursor.current = page.next_cursor
          ? { value: page.next_cursor, version: page.catalog_version }
          : null;
        setRefreshedAt(page.last_refreshed_at);
      } catch (e) {
        if (identity === request.current)
          setError(friendlyError(e instanceof ApiClientError ? e.code : undefined));
      } finally {
        if (identity === request.current) {
          pending.current = false;
          setPhase('idle');
        }
      }
    },
    [api, order],
  );
  const refreshFeed = useCallback(() => load('refresh'), [load]);
  const { items: openItems, offline } = useOpenListings(
    items,
    version,
    phase !== 'idle',
    refreshFeed,
  );

  useEffect(() => {
    void load('loading');
    return () => {
      request.current++;
    };
  }, [load]);

  useFocusEffect(
    useCallback(() => {
      let current = true;
      setFocused(true);
      const refreshDevice = () => {
        void loadRecentSearches()
          .then((r) => {
            if (current) setRecent(r);
          })
          .catch(() => undefined);
        void latestJob()
          .then((job) => {
            if (current) setResumable(job);
          })
          .catch(() => undefined);
      };
      refreshDevice();
      void Promise.all([loadSupplies(), loadPreferences(), latestJob()])
        .then(([existing, profile, job]) => {
          if (!current) return;
          setProducts(existing ?? []);
          if (firstVisit.current && existing === null && !job) setSetup({ existing, profile });
          firstVisit.current = false;
        })
        .catch(() => {
          if (current) setProfileError(true);
        })
        .finally(() => {
          if (current) setLoaded(true);
        });
      const sub = AppState.addEventListener('change', (state) => {
        if (state === 'active') {
          refreshDevice();
        }
      });
      return () => {
        current = false;
        setFocused(false);
        sub.remove();
      };
    }, []),
  );

  const submit = (text: string) => {
    const q = text.trim();
    if (q.length < 2) {
      setPromptQuery(true);
      searchField.current?.focus();
      return;
    }
    setPromptQuery(false);
    router.push({ pathname: '/results', params: { q } });
  };
  const openTender = useCallback((bid: string) => router.push(tenderHref(bid)), [router]);

  const header = (
    <>
      <View style={{ backgroundColor: colors.background }}>
        <View
          style={{
            width: '100%',
            maxWidth: 840,
            alignSelf: 'center',
            paddingHorizontal: spacing.md,
            paddingTop: spacing.sm,
            paddingBottom: spacing.md,
            gap: spacing.sm,
          }}
        >
          <View style={{ flexDirection: 'row', alignItems: 'center' }}>
            <View style={{ flex: 1 }}>
              <SellerBrand />
            </View>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Tender alerts"
              style={{ width: 44, height: 48, justifyContent: 'center', alignItems: 'center' }}
              onPress={() => setTab('Activity')}
            >
              <Ionicons name="notifications-outline" size={22} color={colors.textPrimary} />
            </Pressable>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Settings and privacy"
              style={{ width: 44, height: 48, justifyContent: 'center', alignItems: 'center' }}
              onPress={() => router.push('/settings')}
            >
              <Ionicons name="help-circle-outline" size={23} color={colors.textPrimary} />
            </Pressable>
          </View>
          <AppText
            style={{ fontWeight: '700', fontSize: 32, lineHeight: 36, letterSpacing: -1.7 }}
            accessibilityRole="header"
          >
            Find GeM tenders.
          </AppText>
          <View
            style={{
              flexDirection: 'row',
              alignItems: 'center',
              backgroundColor: colors.surface,
              borderRadius: 22,
              borderWidth: 2,
              borderColor: colors.primary,
              padding: 5,
              paddingLeft: spacing.md,
              marginTop: 6,
              gap: 4,
            }}
          >
            <TextInput
              ref={searchField}
              testID="search-input"
              accessibilityLabel="What do you sell?"
              placeholder="Product or bid no."
              placeholderTextColor={colors.textSecondary}
              value={query}
              onChangeText={(text) => {
                setQuery(text);
                if (text.trim().length >= 2) setPromptQuery(false);
              }}
              onSubmitEditing={() => submit(query)}
              returnKeyType="search"
              autoCapitalize="none"
              autoCorrect={false}
              maxLength={200}
              style={{
                flex: 1,
                minWidth: 0,
                minHeight: 48,
                color: colors.textPrimary,
                fontSize: type.body.fontSize,
              }}
            />
            <Pressable
              testID="search-submit"
              accessibilityRole="button"
              accessibilityLabel="Search tenders"
              onPress={() => submit(query)}
              style={({ pressed }) => ({
                minHeight: 48,
                maxWidth: '48%',
                paddingHorizontal: 15,
                borderRadius: 16,
                flexDirection: 'row',
                alignItems: 'center',
                justifyContent: 'center',
                gap: 6,
                backgroundColor: pressed ? colors.primaryPressed : colors.primary,
              })}
            >
              <Ionicons name="search" color={colors.onPrimary} size={19} />
              <AppText style={{ fontWeight: '700', color: colors.onPrimary, flexShrink: 1 }}>
                Search
              </AppText>
            </Pressable>
          </View>
          {promptQuery && (
            <AppText variant="callout" tone="accent" accessibilityLiveRegion="polite">
              Enter at least 2 characters, like RO or AC.
            </AppText>
          )}
          {recent.length > 0 && query.length > 0 && (
            <ScrollView
              horizontal
              showsHorizontalScrollIndicator={false}
              keyboardShouldPersistTaps="handled"
              contentContainerStyle={{ alignItems: 'center', gap: spacing.sm }}
            >
              <AppText variant="caption" style={{ color: colors.textSecondary }}>
                Recent
              </AppText>
              {recent.map((value) => (
                <Pressable
                  key={value}
                  accessibilityRole="button"
                  accessibilityLabel={'Search again for ' + value}
                  onPress={() => submit(value)}
                  style={({ pressed }) => ({
                    minHeight: 48,
                    justifyContent: 'center',
                    opacity: pressed ? 0.7 : 1,
                  })}
                >
                  <View
                    style={{
                      paddingVertical: 7,
                      paddingHorizontal: 12,
                      borderRadius: radius.pill,
                      backgroundColor: colors.brandTint,
                      maxWidth: 230,
                    }}
                  >
                    <AppText
                      variant="caption"
                      style={{ color: colors.onBrand, fontWeight: '500' }}
                      numberOfLines={1}
                    >
                      {value}
                    </AppText>
                  </View>
                </Pressable>
              ))}
            </ScrollView>
          )}
        </View>
      </View>
      <View style={{ padding: spacing.md, gap: 12 }}>
        {offline && <OfflineBanner />}
        {profileError && <Banner tone="danger" message="Could not open your saved products." />}
        <View
          style={{ flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' }}
        >
          <AppText variant="headline" style={{ flex: 1 }}>
            {products.length ? 'Your products' : 'Explore products'}
          </AppText>
          <AppButton
            testID="edit-supplies"
            label={products.length ? 'Edit' : 'Choose products'}
            kind="ghost"
            icon={products.length ? 'pencil' : 'add'}
            onPress={() => void openSetup()}
          />
        </View>
        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={{ gap: 10 }}
        >
          {(products.length ? products : EXAMPLES).map((name) => (
            <View key={name} style={{ width: 108 }}>
              <ProductTile name={name} onPress={() => submit(name)} />
            </View>
          ))}
        </ScrollView>

        <Collections search={submit} />
        {resumable ? (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={
              resumable.awaitingPreferences ? 'Finish preferences' : 'Open analysis'
            }
            testID="resume-banner"
            onPress={() =>
              router.push(
                resumable.awaitingPreferences
                  ? { pathname: '/preferences', params: { q: resumable.query } }
                  : '/analysis/' + encodeURIComponent(resumable.jobId),
              )
            }
            style={({ pressed }) => ({
              flexDirection: 'row',
              alignItems: 'center',
              gap: 12,
              padding: spacing.md,
              borderRadius: radius.md,
              backgroundColor: pressed ? colors.surfaceSunken : colors.primarySubtle,
            })}
          >
            <Ionicons name="sparkles-outline" size={20} color={colors.onPrimarySubtle} />
            <View style={{ flex: 1, gap: 2 }}>
              <AppText variant="caption" tone="secondary">
                {resumable.awaitingPreferences ? 'Finish your preferences' : 'Recent analysis'}
              </AppText>
              <AppText variant="headline" numberOfLines={1}>
                {resumable.query}
              </AppText>
            </View>
            <Ionicons name="arrow-forward" size={20} color={colors.onPrimarySubtle} />
          </Pressable>
        ) : null}
        <View
          style={{
            flexDirection: 'row',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: spacing.sm,
          }}
        >
          <View style={{ gap: spacing.xs }}>
            <AppText variant="title" accessibilityRole="header">
              Open tenders
            </AppText>
            {phase !== 'loading' ? (
              <AppText variant="caption" tone="secondary" testID="catalog-time">
                {relativeCatalogTime(refreshedAt)}
              </AppText>
            ) : null}
          </View>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={'Sort by ' + (order === 'closing_soon' ? 'newest' : 'closing soon')}
            onPress={() => setOrder(order === 'closing_soon' ? 'newest' : 'closing_soon')}
            style={({ pressed }) => ({
              minHeight: 48,
              flexDirection: 'row',
              alignItems: 'center',
              gap: 6,
              opacity: pressed ? 0.6 : 1,
            })}
          >
            <Ionicons name="swap-vertical" size={16} color={colors.primary} />
            <AppText variant="label" tone="accent">
              {order === 'closing_soon' ? 'Closing soon' : 'Newest'}
            </AppText>
          </Pressable>
        </View>
        {error ? (
          <Banner
            tone="danger"
            message={error}
            action={{ label: 'Try again', onPress: () => void load('refresh') }}
          />
        ) : null}
      </View>
    </>
  );

  if (!loaded) return <Skeleton lines={6} testID="setup-loading" />;
  if (setup)
    return (
      <Counts.Provider value={counts}>
        <SupplySetup
          {...setup}
          onDone={(names) => {
            setProducts(names);
            setSetup(null);
          }}
        />
      </Counts.Provider>
    );
  return (
    <SafeAreaView
      style={{ flex: 1, backgroundColor: colors.background }}
      edges={['top', 'bottom', 'left', 'right']}
    >
      {focused ? <StatusBar style={dark ? 'light' : 'dark'} /> : null}
      <Counts.Provider value={counts}>
        {tab === 'Search' ? (
          <FlatList
            ref={feed}
            testID="feed-list"
            data={openItems}
            keyExtractor={(t) => t.bid_number}
            renderItem={({ item }) => (
              <TenderRow tender={item} onPress={openTender} showStatus={false} />
            )}
            ListHeaderComponent={header}
            ListEmptyComponent={
              phase !== 'idle' ? (
                <Skeleton lines={6} testID="feed-skeleton" />
              ) : error ? undefined : (
                <View style={{ padding: spacing.md, gap: spacing.md }}>
                  <AppText tone="secondary">No open tenders are in the catalog yet.</AppText>
                  <AppButton
                    kind="secondary"
                    label="Refresh catalog view"
                    icon="refresh"
                    onPress={() => void load('refresh')}
                  />
                </View>
              )
            }
            onEndReachedThreshold={0.4}
            onEndReached={() => {
              if (!error) void load('more');
            }}
            ListFooterComponent={phase === 'more' ? <Skeleton lines={2} /> : undefined}
            refreshControl={
              <RefreshControl
                refreshing={phase === 'refresh'}
                onRefresh={() => void load('refresh')}
                tintColor={colors.primary}
              />
            }
            keyboardShouldPersistTaps="handled"
            contentContainerStyle={{
              width: '100%',
              maxWidth: 840,
              alignSelf: 'center',
              paddingBottom: spacing.xxl,
            }}
            style={{ backgroundColor: colors.background }}
          />
        ) : (
          <Library activity={tab === 'Activity'} search={submit} recent={recent} />
        )}
      </Counts.Provider>
      <LifetimeOffer />
      <TabBar
        tab={tab}
        onChange={(t) => {
          if (t === tab) feed.current?.scrollToOffset({ offset: 0, animated: true });
          setTab(t);
        }}
      />
    </SafeAreaView>
  );
}
