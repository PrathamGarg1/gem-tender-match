import { useCallback, useEffect, useRef, useState } from 'react';
import { FlatList, Pressable, RefreshControl, TextInput, View } from 'react-native';
import { useFocusEffect, useRouter } from 'expo-router';
import Ionicons from '@expo/vector-icons/Ionicons';
import { ApiClientError, type TenderSummary } from '@onbusiness/api-client';
import { friendlyError } from '@onbusiness/shared-types';
import { useApi } from '../src/api';
import { OfflineBanner } from '../src/components/OfflineBanner';
import { TenderRow } from '../src/components/TenderRow';
import { AppButton, AppText, Banner, Skeleton } from '../src/components/ui';
import { relativeCatalogTime, tenderHref } from '../src/format';
import { latestJob, loadRecentSearches, type StoredJob } from '../src/storage';
import { useTheme } from '../src/theme';

export default function Home() {
  const api = useApi();
  const router = useRouter();
  const { colors, spacing, radius, type, minTouch } = useTheme();
  const [query, setQuery] = useState('');
  const [recent, setRecent] = useState<string[]>([]);
  const [resumable, setResumable] = useState<StoredJob | null>(null);
  const [items, setItems] = useState<TenderSummary[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [refreshedAt, setRefreshedAt] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(
    async (reset: boolean) => {
      setError(null);
      try {
        const page = await api.feed({ cursor: reset ? null : cursor, limit: 30 });
        setItems((prev) => (reset ? page.items : [...prev, ...page.items]));
        setCursor(page.next_cursor);
        setRefreshedAt(page.last_refreshed_at);
      } catch (e) {
        setError(friendlyError(e instanceof ApiClientError ? e.code : undefined));
      } finally {
        setLoading(false);
        setLoadingMore(false);
      }
    },
    [api, cursor],
  );

  const loadFirst = useRef(load);
  useEffect(() => {
    void loadFirst.current(true);
  }, []);

  useFocusEffect(
    useCallback(() => {
      void loadRecentSearches().then(setRecent);
      void latestJob().then(setResumable);
    }, []),
  );

  const submit = (text: string) => {
    const q = text.trim();
    if (q.length < 2) return;
    router.push({ pathname: '/results', params: { q } });
  };

  const openTender = useCallback((bid: string) => router.push(tenderHref(bid)), [router]);

  const header = (
    <View style={{ padding: spacing.md, gap: spacing.md }}>
      <View style={{ gap: spacing.sm }}>
        <AppText variant="title" accessibilityRole="header" nativeID="search-label">
          What do you sell?
        </AppText>
        <View
          style={{
            flexDirection: 'row',
            alignItems: 'center',
            backgroundColor: colors.surface,
            borderColor: colors.borderStrong,
            borderWidth: 1,
            borderRadius: radius.md,
            paddingLeft: spacing.md,
          }}
        >
          <Ionicons
            name="search"
            size={20}
            color={colors.textSecondary}
            importantForAccessibility="no"
          />
          <TextInput
            testID="search-input"
            accessibilityLabel="What do you sell?"
            accessibilityLabelledBy="search-label"
            placeholder="For example: RO plant, AC, UPS"
            placeholderTextColor={colors.textSecondary}
            value={query}
            onChangeText={setQuery}
            onSubmitEditing={() => submit(query)}
            returnKeyType="search"
            autoCapitalize="none"
            autoCorrect={false}
            maxLength={200}
            style={{
              flex: 1,
              minHeight: minTouch + 4,
              paddingHorizontal: spacing.sm,
              color: colors.textPrimary,
              fontSize: type.body.fontSize,
            }}
          />
        </View>
        <AppButton
          testID="search-submit"
          label="Search tenders"
          icon="search"
          onPress={() => submit(query)}
          disabled={query.trim().length < 2}
        />
      </View>
      {recent.length > 0 ? (
        <View style={{ gap: spacing.xs }}>
          <AppText variant="caption" tone="secondary">
            Recent searches (kept on this device only)
          </AppText>
          <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm }}>
            {recent.map((r) => (
              <Pressable
                key={r}
                accessibilityRole="button"
                accessibilityLabel={`Search again for ${r}`}
                onPress={() => submit(r)}
                style={({ pressed }) => ({
                  minHeight: minTouch,
                  justifyContent: 'center',
                  paddingHorizontal: spacing.md,
                  borderRadius: radius.pill,
                  backgroundColor: pressed ? colors.primarySubtle : colors.surface,
                  borderWidth: 1,
                  borderColor: colors.border,
                })}
              >
                <AppText variant="callout">{r}</AppText>
              </Pressable>
            ))}
          </View>
        </View>
      ) : null}
      {resumable ? (
        <Banner
          testID="resume-banner"
          tone="info"
          title="Analysis in progress"
          message={`Your analysis for "${resumable.query}" is still available.`}
          action={{
            label: 'Open analysis',
            onPress: () => router.push(`/analysis/${encodeURIComponent(resumable.jobId)}`),
          }}
        />
      ) : null}
      <OfflineBanner />
      <View style={{ flexDirection: 'row', justifyContent: 'space-between', alignItems: 'center' }}>
        <AppText variant="headline" accessibilityRole="header">
          Open tenders closing soon
        </AppText>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel="Settings and privacy"
          onPress={() => router.push('/settings')}
          hitSlop={8}
          style={{
            minWidth: minTouch,
            minHeight: minTouch,
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          <Ionicons name="settings-outline" size={22} color={colors.primary} />
        </Pressable>
      </View>
      {!loading ? (
        <AppText variant="caption" tone="secondary" testID="catalog-time">
          {relativeCatalogTime(refreshedAt)}
        </AppText>
      ) : null}
      {error ? (
        <Banner
          tone="danger"
          message={error}
          action={{ label: 'Try again', onPress: () => void load(true) }}
        />
      ) : null}
    </View>
  );

  return (
    <FlatList
      testID="feed-list"
      data={items}
      keyExtractor={(t) => t.bid_number}
      renderItem={({ item }) => <TenderRow tender={item} onPress={openTender} showStatus={false} />}
      ListHeaderComponent={header}
      ListEmptyComponent={
        loading ? (
          <Skeleton lines={6} testID="feed-skeleton" />
        ) : error ? undefined : (
          <View style={{ padding: spacing.md }}>
            <AppText tone="secondary">No open tenders are in the catalog yet.</AppText>
          </View>
        )
      }
      onEndReachedThreshold={0.5}
      onEndReached={() => {
        if (cursor && !loadingMore) {
          setLoadingMore(true);
          void load(false);
        }
      }}
      ListFooterComponent={loadingMore ? <Skeleton lines={2} /> : undefined}
      refreshControl={
        <RefreshControl
          refreshing={false}
          onRefresh={() => void load(true)}
          tintColor={colors.primary}
        />
      }
      keyboardShouldPersistTaps="handled"
      contentInsetAdjustmentBehavior="automatic"
      style={{ backgroundColor: colors.background }}
    />
  );
}
