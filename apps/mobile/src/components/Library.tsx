import { productColors } from '@onbusiness/design-tokens';
import { useCallback, useState } from 'react';
import { Pressable, View, ScrollView, Alert } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import { useFocusEffect, useRouter } from 'expo-router';
import { bookmarked, toggleBookmark, listJobs, type BookmarkData } from '../storage';
import { useTheme } from '../theme';
import { AppText, AppButton } from './ui';
import { tenderHref } from '../format';

const tabs = ['Search', 'Saved', 'Activity'] as const;
export type Tab = (typeof tabs)[number];

let current: Promise<BookmarkData[]> | null = null;
const subscribers = new Set<(bid: string, saved: boolean) => void>();
export function Bookmark({ item }: { item: BookmarkData }) {
  const [saved, setSaved] = useState(false);
  const { colors } = useTheme();
  useFocusEffect(
    useCallback(() => {
      let active = true;
      const receive = (id: string, on: boolean) => {
        if (id === item.bid_number) setSaved(on);
      };
      subscribers.add(receive);
      current ??= bookmarked().finally(() => {
        current = null;
      });
      void current
        .then((rows) => {
          if (active) setSaved(rows.some((r) => r.bid_number === item.bid_number));
        })
        .catch(() => undefined);
      return () => {
        active = false;
        subscribers.delete(receive);
      };
    }, [item.bid_number]),
  );
  return (
    <Pressable
      accessibilityLabel={(saved ? 'Unsave ' : 'Save ') + item.bid_number}
      accessibilityRole="button"
      accessibilityState={{ selected: saved }}
      style={{ minWidth: 44, minHeight: 48, justifyContent: 'center', alignItems: 'center' }}
      onPress={() =>
        void toggleBookmark(item)
          .then((next) => {
            for (const notify of subscribers) notify(item.bid_number, next);
          })
          .catch(() => Alert.alert('Could not update saved tenders'))
      }
    >
      <Ionicons
        name={saved ? 'bookmark' : 'bookmark-outline'}
        size={22}
        color={saved ? colors.primary : colors.textPrimary}
      />
    </Pressable>
  );
}
export function TabBar({ tab, onChange }: { tab: Tab; onChange: (s: Tab) => void }) {
  return (
    <View
      style={{
        flexDirection: 'row',
        borderRadius: 45,
        padding: 6,
        marginTop: 5,
        marginBottom: 8,
        width: '92%',
        maxWidth: 540,
        alignSelf: 'center',
        backgroundColor: productColors.ink,
      }}
    >
      {tabs.map((name, i) => (
        <Pressable
          accessibilityRole="tab"
          accessibilityLabel={name}
          accessibilityState={{ selected: tab === name }}
          key={name}
          onPress={() => onChange(name)}
          style={{
            flex: 1,
            minHeight: 48,
            flexDirection: 'row',
            borderRadius: 44,
            gap: 5,
            alignItems: 'center',
            justifyContent: 'center',
            backgroundColor: tab === name ? productColors.paper : 'transparent',
          }}
        >
          <Ionicons
            name={i === 0 ? 'search' : i === 1 ? 'bookmark-outline' : 'time-outline'}
            size={18}
            color={name === tab ? productColors.customInk : 'white'}
          />
          <AppText
            style={{
              fontSize: 14,
              fontWeight: '600',
              letterSpacing: -0.4,
              color: name === tab ? productColors.ink : 'white',
            }}
          >
            {name}
          </AppText>
        </Pressable>
      ))}
    </View>
  );
}
export function Library({
  activity,
  search,
  recent,
}: {
  activity: boolean;
  search: (s: string) => void;
  recent: string[];
}) {
  const router = useRouter();
  const { colors } = useTheme();
  const [items, setItems] = useState<BookmarkData[]>([]);
  const [jobs, setJobs] = useState<{ jobId: string; query: string }[]>([]);
  const [failed, setFailed] = useState(false);
  useFocusEffect(
    useCallback(() => {
      let active = true;
      const changed = (id: string, on: boolean) => {
        if (!on) setItems((rows) => rows.filter((r) => r.bid_number !== id));
      };
      subscribers.add(changed);
      void Promise.all([bookmarked(), listJobs()])
        .then(([saved, h]) => {
          if (active) {
            setItems(saved.reverse());
            setJobs(
              h
                .filter((j) => !j.expiresAt || Date.parse(j.expiresAt) > Date.now())
                .map(({ jobId, query }) => ({ jobId, query })),
            );
          }
        })
        .catch(() => {
          if (active) setFailed(true);
        });
      return () => {
        active = false;
        subscribers.delete(changed);
      };
    }, []),
  );
  return (
    <ScrollView
      style={{ flex: 1 }}
      contentContainerStyle={{
        padding: 20,
        gap: 12,
        width: '100%',
        maxWidth: 650,
        alignSelf: 'center',
      }}
    >
      <AppText variant="display">{activity ? 'Activity' : 'Saved tenders'}</AppText>
      {failed && <AppText>Could not read this device’s history.</AppText>}
      {activity ? (
        <>
          <AppText variant="title">Tender checks</AppText>
          {!jobs.length && (
            <AppText tone="secondary">Your recent PDF checks will appear here.</AppText>
          )}
          {jobs.map((j) => (
            <AppButton
              key={j.jobId}
              label={j.query}
              kind="secondary"
              icon="document-text-outline"
              onPress={() => router.push('/analysis/' + encodeURIComponent(j.jobId))}
            />
          ))}
          <AppButton
            kind="ghost"
            icon="notifications-outline"
            label="Notification settings"
            onPress={() => router.push('/settings')}
          />
          <AppText variant="title">Recent searches</AppText>
          {recent.map((q) => (
            <AppButton kind="ghost" label={q} key={q} icon="search" onPress={() => search(q)} />
          ))}
        </>
      ) : (
        <>
          {!items.length && (
            <AppText tone="secondary">Tap the bookmark beside a tender to keep it here.</AppText>
          )}
          {items.map((item) => (
            <View
              key={item.bid_number}
              style={{
                flexDirection: 'row',
                borderBottomWidth: 1,
                borderColor: colors.border,
                paddingVertical: 12,
              }}
            >
              <Pressable
                accessibilityRole="button"
                onPress={() => router.push(tenderHref(item.bid_number))}
                style={{ flex: 1, gap: 6 }}
              >
                <AppText variant="caption" tone="accent">
                  {item.bid_number}
                </AppText>
                <AppText variant="headline">{item.title}</AppText>
                {item.end_at && Date.parse(item.end_at) <= Date.now() && (
                  <AppText tone="secondary">Closed</AppText>
                )}
              </Pressable>
              <Bookmark item={item} />
            </View>
          ))}
        </>
      )}
    </ScrollView>
  );
}
