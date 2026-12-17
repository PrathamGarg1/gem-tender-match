import { Bookmark } from '../../src/components/Library';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ScrollView,
  View,
  RefreshControl,
  AppState,
  Pressable,
  type LayoutChangeEvent,
} from 'react-native';
import { useLocalSearchParams, useRouter } from 'expo-router';
import { openUrl } from '../../src/document';
import { SafeAreaView } from 'react-native-safe-area-context';
import { ApiClientError, type EvidenceReference, type TenderDetail } from '@onbusiness/api-client';
import { friendlyError, formatIst, READ_STATUS_LABELS } from '@onbusiness/shared-types';
import { useApi } from '../../src/api';
import { requirementText } from '../../src/components/RecommendationCard';
import { StatusPill } from '../../src/components/StatusPill';
import { AppButton, AppText, Banner, Card, Skeleton } from '../../src/components/ui';
import { decodeBid } from '../../src/format';
import { useReducedMotion, useTheme } from '../../src/theme';
import { AdvancedSearch } from '../../src/components/AdvancedSearch';
import { IllustratedHeading, TenderArt } from '../../src/components/TenderArt';
import Ionicons from '@expo/vector-icons/Ionicons';

const KEY_TERMS = [
  'emd_amount',
  'min_turnover_lakh',
  'experience_years',
  'epbg_percentage',
  'mse_relaxation',
  'startup_relaxation',
  'delivery_days',
  'emd_required',
  'epbg_required',
  'epbg_duration_months',
  'startup_relaxation_experience',
  'startup_relaxation_turnover',
  'mse_relaxation_experience',
  'mse_relaxation_turnover',
  'documents_required',
  'past_performance_percent',
];
function termPriority(key: string) {
  if (key.startsWith('emd_schedule_')) return 0;
  const i = KEY_TERMS.indexOf(key);
  return i < 0 ? KEY_TERMS.length : i;
}

function EvidenceToggle({
  ids,
  evidence,
  summary,
}: {
  summary?: React.ReactNode;
  ids: string[];
  evidence: Map<string, EvidenceReference>;
}) {
  const { colors, spacing, radius } = useTheme();
  const [open, setOpen] = useState(false);
  const lines = ids.map((id) => evidence.get(id)).filter((e): e is EvidenceReference => Boolean(e));
  if (lines.length === 0) return summary ?? null;
  return (
    <View style={{ gap: spacing.xs }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
        {summary ? <View style={{ flexGrow: 1, flexBasis: 140, gap: 3 }}>{summary}</View> : null}
        <Pressable
          accessibilityRole="button"
          accessibilityState={{ expanded: open }}
          accessibilityLabel={open ? 'Hide source lines' : 'Show source (' + lines.length + ')'}
          onPress={() => setOpen((v) => !v)}
          style={({ pressed }) => ({
            minHeight: 48,
            paddingHorizontal: summary ? 5 : 9,
            alignSelf: 'flex-start',
            borderRadius: 10,
            gap: 4,
            flexDirection: 'row',
            alignItems: 'center',
            backgroundColor: pressed ? colors.primarySubtle : 'transparent',
          })}
        >
          <Ionicons name="document-text-outline" size={16} color={colors.primary} />
          <AppText variant="label" tone="accent" style={{ flexShrink: 1 }}>
            {summary
              ? open
                ? 'Hide'
                : 'Source'
              : open
                ? 'Hide source lines'
                : 'Show source' +
                  (lines.length === 1 && lines[0]?.page
                    ? ' · p. ' + lines[0].page
                    : ' (' + lines.length + ')')}
          </AppText>
          <Ionicons name={open ? 'chevron-up' : 'chevron-down'} size={15} color={colors.primary} />
        </Pressable>
      </View>
      {open
        ? lines.map((line) => (
            <View
              key={line.evidence_id}
              style={{
                backgroundColor: colors.surfaceSunken,
                borderRadius: radius.sm,
                padding: spacing.sm,
                gap: spacing.xxs,
              }}
            >
              <AppText variant="callout" selectable>
                {line.text}
              </AppText>
              <AppText variant="caption" tone="secondary">
                {[
                  line.file_name ?? 'Main tender document',
                  line.page ? `page ${line.page}` : null,
                  line.sheet ? `sheet ${line.sheet}` : null,
                  line.row ? `row ${line.row}` : null,
                  line.ocr ? 'read by OCR' : null,
                ]
                  .filter(Boolean)
                  .join(' · ')}
              </AppText>
              <AppButton
                kind="ghost"
                label="Open original file"
                icon="open-outline"
                onPress={() => openUrl(line.source_url)}
              />
            </View>
          ))
        : null}
    </View>
  );
}

function Fact({
  label,
  value,
  ids,
  evidence,
  conflict,
}: {
  label: string;
  value: string;
  ids: string[];
  evidence: Map<string, EvidenceReference>;
  conflict?: boolean;
}) {
  const { colors } = useTheme();
  return (
    <View style={{ gap: 4, paddingTop: 12, borderTopWidth: 1, borderColor: colors.border }}>
      <EvidenceToggle
        ids={ids}
        evidence={evidence}
        summary={
          <>
            <AppText variant="caption" tone={conflict ? 'danger' : 'secondary'}>
              {label}
            </AppText>
            <AppText
              variant="body"
              style={{ fontWeight: '600' }}
              tone={conflict ? 'caution' : 'primary'}
            >
              {value}
            </AppText>
          </>
        }
      />
    </View>
  );
}

export default function TenderDetailScreen() {
  const api = useApi();
  const { spacing, colors } = useTheme();
  const router = useRouter();
  const reduce = useReducedMotion();
  const scroll = useRef<React.ComponentRef<typeof ScrollView>>(null);
  const positions = useRef<Record<string, number>>({});
  const anchor = (key: string) => (e: LayoutChangeEvent) => {
    positions.current[key] = e.nativeEvent.layout.y;
  };
  const params = useLocalSearchParams<{ bid: string }>();
  const bid = decodeBid(params.bid);
  const [detail, setDetail] = useState<TenderDetail | null>(null);
  const request = useRef(0);
  const [refreshing, setRefreshing] = useState(false);
  const [rowsShown, setRowsShown] = useState(10);
  const [moreTerms, setMoreTerms] = useState(false);
  const [showEarlier, setShowEarlier] = useState(false);
  const [foreground, setForeground] = useState(AppState.currentState !== 'background');
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const id = ++request.current;
    setRefreshing(true);
    setError(null);
    try {
      const value = await api.tender(bid);
      if (id === request.current) setDetail(value);
    } catch (e) {
      if (id === request.current)
        setError(friendlyError(e instanceof ApiClientError ? e.code : undefined));
    } finally {
      if (id === request.current) setRefreshing(false);
    }
  }, [api, bid]);

  useEffect(() => {
    setDetail(null);
    setRowsShown(10);
    setMoreTerms(false);
    setShowEarlier(false);
    void load();
    const subscription = AppState.addEventListener('change', (status) => {
      setForeground(status === 'active');
      if (status === 'active') void load();
    });
    return () => {
      request.current++;
      subscription.remove();
    };
  }, [load]);

  useEffect(() => {
    if (
      !foreground ||
      !detail ||
      refreshing ||
      error ||
      ['not_read', 'ready', 'failed', 'incomplete'].includes(detail.read_status)
    )
      return;
    const timer = setTimeout(() => void load(), 5000);
    return () => clearTimeout(timer);
  }, [foreground, detail, refreshing, error, load]);

  useEffect(() => {
    if (!foreground || !detail?.summary.is_open || !detail.summary.end_at) return;
    const until = Date.parse(detail.summary.end_at) - Date.now();
    if (!Number.isFinite(until) || until > 2147483647) return;
    // The server might be unreachable at closing time.
    const timer = setTimeout(
      () => {
        setDetail((current) =>
          current === detail
            ? { ...detail, summary: { ...detail.summary, is_open: false } }
            : current,
        );
      },
      Math.max(0, until),
    );
    return () => clearTimeout(timer);
  }, [foreground, detail]);

  const evidence = useMemo(
    () => new Map((detail?.evidence ?? []).map((e) => [e.evidence_id, e])),
    [detail],
  );

  if (error && !detail) {
    return (
      <View style={{ padding: spacing.md }}>
        <Banner
          tone="danger"
          message={error}
          action={{ label: 'Try again', onPress: () => void load() }}
        />
      </View>
    );
  }
  if (!detail) return <Skeleton lines={8} testID="detail-skeleton" />;

  const s = detail.summary;
  const emd =
    !detail.flags.stale &&
    detail.requirements.find((r) => r.key === 'emd_amount' && r.status !== 'absent');
  const read = detail.read_status === 'ready' || detail.read_status === 'incomplete';
  const place = !detail.flags.stale && detail.places[0];
  const hasSchedule = detail.boq_rows.length > 0;
  const itemGroups = [
    { title: 'Bill of quantities', items: detail.boq_rows },
    { title: hasSchedule ? 'Document items' : 'Items and quantities', items: detail.items },
  ].filter((group) => group.items.length > 0);
  const facts = detail.requirements
    .filter((r) => r.status !== 'absent')
    .sort(
      (a, b) =>
        Number(b.status === 'conflict') - Number(a.status === 'conflict') ||
        termPriority(a.key) - termPriority(b.key),
    );
  const visibleTerms = Math.max(7, facts.filter((r) => r.status === 'conflict').length);
  const flags = detail.flags;
  const risks = detail.special.filter((point) => point.severity === 'rejection_risk');
  const important = detail.special.filter((point) => point.severity !== 'rejection_risk');
  const links = [
    { label: 'Risks', count: risks.length },
    { label: 'Eligibility', count: facts.length },
    { label: 'Key points', count: important.length },
    { label: 'Items', count: itemGroups.length },
    { label: 'Delivery', count: detail.places.length },
    { label: 'Files', count: detail.attachments.length },
  ].filter((link) => link.count > 0);
  const canCheck =
    s.is_open &&
    !flags.stale &&
    detail.read_status === 'not_read' &&
    /^GEM\/\d{4}\/[BR]\/\d+$/i.test(s.bid_number);
  return (
    <SafeAreaView style={{ flex: 1 }} edges={['bottom', 'left', 'right']}>
      <ScrollView
        ref={scroll}
        testID="detail-scroll"
        refreshControl={<RefreshControl refreshing={refreshing} onRefresh={() => void load()} />}
        contentContainerStyle={{
          width: '100%',
          maxWidth: 760,
          alignSelf: 'center',
          padding: spacing.md,
          gap: spacing.md,
          paddingBottom: spacing.xxl,
        }}
      >
        {error ? (
          <Banner
            tone="danger"
            message={error}
            action={{ label: 'Retry', onPress: () => void load() }}
          />
        ) : null}
        {!s.is_open ? (
          <Banner
            tone="info"
            title="Bidding closed"
            message="This tender is no longer accepting bids."
          />
        ) : null}
        <View style={{ gap: 12 }}>
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
            <TenderArt title={s.title} size={60} />
            <AppText variant="label" tone="accent" style={{ flex: 1 }} selectable>
              {s.bid_number}
            </AppText>
            <Bookmark item={s} />
          </View>
          <AppText
            accessibilityRole="header"
            style={{ fontSize: 26, lineHeight: 30, letterSpacing: -1, fontWeight: '700' }}
          >
            {s.title}
          </AppText>
          {s.department || s.ministry ? (
            <AppText variant="callout" tone="secondary">
              {[...new Set([s.department, s.ministry].filter(Boolean))].join(' · ')}
            </AppText>
          ) : null}
          <View
            style={{ borderRadius: 18, backgroundColor: colors.primarySubtle, padding: 14, gap: 9 }}
          >
            <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
              <Ionicons name="calendar-outline" size={18} color={colors.onPrimarySubtle} />
              <AppText variant="label" style={{ flex: 1, color: colors.onPrimarySubtle }}>
                {s.end_at
                  ? (s.is_open ? 'Closes ' : 'Closed ') + formatIst(s.end_at)
                  : 'Closing date not listed'}
              </AppText>
            </View>
            {place ? (
              <View style={{ flexDirection: 'row', gap: 8, alignItems: 'center' }}>
                <Ionicons name="location-outline" color={colors.onPrimarySubtle} size={18} />
                <AppText variant="callout" style={{ flex: 1 }}>
                  {[place.city, place.state].filter(Boolean).join(', ')}
                  {detail.places.length > 1 ? ' + ' + (detail.places.length - 1) + ' more' : ''}
                </AppText>
              </View>
            ) : null}
            {s.quantity !== null || emd ? (
              <View
                style={{ flexDirection: 'row', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}
              >
                {s.quantity !== null ? (
                  <AppText variant="label">{'Qty ' + s.quantity.toLocaleString('en-IN')}</AppText>
                ) : null}
                {emd ? (
                  <AppText variant="label" tone={emd.status === 'conflict' ? 'caution' : 'primary'}>
                    {'EMD ' + requirementText(emd)}
                  </AppText>
                ) : null}
              </View>
            ) : null}
          </View>
          <View
            style={{
              flexDirection: 'row',
              alignItems: 'center',
              gap: spacing.sm,
              flexWrap: 'wrap',
            }}
          >
            {detail.read_status !== 'incomplete' &&
            detail.read_status !== 'failed' &&
            detail.read_status !== 'not_read' ? (
              <StatusPill status={detail.read_status} />
            ) : null}
            {detail.checked_at ? (
              <AppText
                variant="caption"
                tone="secondary"
              >{`Checked ${formatIst(detail.checked_at)}`}</AppText>
            ) : null}
          </View>
        </View>
        {!read && !flags.stale && detail.read_status === 'not_read' ? (
          canCheck ? (
            <View testID="not-read" style={{ gap: 20 }}>
              <View style={{ gap: 12 }}>
                <AppText variant="headline" accessibilityRole="header">
                  What can I check in this bid?
                </AppText>
                <View style={{ flexDirection: 'row', gap: 8 }}>
                  {(
                    [
                      ['eligibility', 'Eligibility'],
                      ['risks', 'Bid risks'],
                      ['points', 'Key points'],
                    ] as const
                  ).map(([kind, label]) => (
                    <View key={kind} style={{ flex: 1, alignItems: 'center', gap: 7 }}>
                      <TenderArt kind={kind} size={54} />
                      <AppText variant="label" style={{ textAlign: 'center' }}>
                        {label}
                      </AppText>
                    </View>
                  ))}
                </View>
              </View>
              <AdvancedSearch
                single
                testID="check-one"
                onPress={() =>
                  router.push({ pathname: '/preferences', params: { q: s.bid_number } })
                }
              />
            </View>
          ) : (
            <Banner
              testID="not-read"
              tone="info"
              title={READ_STATUS_LABELS[detail.read_status]}
              message="Documents for this tender are read when it is part of an analysis. Listing details are shown meanwhile."
            />
          )
        ) : null}
        {flags.stale ? (
          <Banner
            tone="caution"
            title="Earlier bid version"
            message="These details come from an older read. Use the current PDF to check the terms."
            action={{
              label: showEarlier ? 'Hide earlier details' : 'View earlier details',
              onPress: () => setShowEarlier(!showEarlier),
            }}
          />
        ) : null}
        {!flags.stale || showEarlier ? (
          <>
            {detail.conflicts.map((c) => {
              const auction = c.field === 'Closing time' && s.bid_number.includes('/R/');
              const label = detail.requirements.find((r) => r.key === c.field)?.label ?? c.field;
              return (
                <Banner
                  key={c.field}
                  tone={auction ? 'info' : 'caution'}
                  title={
                    auction
                      ? 'Reverse auction'
                      : c.field === 'Item breakdown'
                        ? 'Check item quantities'
                        : 'Sources disagree'
                  }
                  message={
                    auction
                      ? 'The auction and original bid have separate closing times. ' +
                        c.values.join(' · ')
                      : c.field === 'Item breakdown'
                        ? 'The total matches, but the documents split the items differently.'
                        : `${label} differs. ${c.values.join(' vs ')}`
                  }
                />
              );
            })}
            {links.length > 1 ? (
              <View style={{ flexDirection: 'row', flexWrap: 'wrap', gap: 6 }}>
                {links.map((link) => (
                  <Pressable
                    key={link.label}
                    accessibilityRole="button"
                    accessibilityLabel={'Jump to ' + link.label}
                    onPress={() => {
                      const y = positions.current[link.label];
                      if (y !== undefined)
                        scroll.current?.scrollTo({ y: Math.max(0, y - 12), animated: !reduce });
                    }}
                    style={({ pressed }) => ({
                      minHeight: 46,
                      alignItems: 'center',
                      flexDirection: 'row',
                      paddingHorizontal: 10,
                      borderRadius: 15,
                      borderWidth: 1,
                      borderColor: colors.border,
                      backgroundColor: pressed ? colors.primarySubtle : colors.surface,
                      gap: 5,
                    })}
                  >
                    <AppText variant="label" tone={link.label === 'Risks' ? 'danger' : 'primary'}>
                      {link.label}
                    </AppText>
                    <Ionicons
                      name="arrow-down"
                      size={14}
                      color={link.label === 'Risks' ? colors.danger : colors.primary}
                    />
                  </Pressable>
                ))}
              </View>
            ) : null}
            {risks.length ? (
              <View onLayout={anchor('Risks')}>
                <Card
                  style={{ borderRadius: 20, backgroundColor: colors.dangerSubtle, borderWidth: 0 }}
                >
                  <IllustratedHeading
                    kind="risks"
                    title={risks.length === 1 ? 'Rejection risk' : 'Rejection risks'}
                    subtitle="Check these conditions before bidding."
                  />
                  {risks.map((sp, i) => (
                    <View
                      key={sp.point + i}
                      style={{
                        borderRadius: 14,
                        paddingHorizontal: 12,
                        paddingTop: 12,
                        paddingBottom: 8,
                        backgroundColor: colors.surface,
                      }}
                    >
                      <AppText variant="body" style={{ fontWeight: '600' }}>
                        {sp.point}
                      </AppText>
                      <EvidenceToggle ids={sp.evidence_ids} evidence={evidence} />
                    </View>
                  ))}
                </Card>
              </View>
            ) : null}
            {facts.length > 0 ? (
              <View onLayout={anchor('Eligibility')}>
                <Card style={{ borderRadius: 20, borderWidth: 1 }}>
                  <IllustratedHeading
                    kind="eligibility"
                    title="Eligibility and terms"
                    subtitle="Tap Source to check the original wording."
                  />
                  {(moreTerms ? facts : facts.slice(0, visibleTerms)).map((r) => (
                    <Fact
                      key={r.key}
                      label={r.label}
                      value={requirementText(r)}
                      ids={r.evidence_ids}
                      evidence={evidence}
                      conflict={r.status === 'conflict'}
                    />
                  ))}
                  {facts.length > visibleTerms ? (
                    <AppButton
                      kind="ghost"
                      icon={moreTerms ? 'chevron-up' : 'chevron-down'}
                      label={moreTerms ? 'Show key terms' : 'View all ' + facts.length + ' terms'}
                      onPress={() => setMoreTerms(!moreTerms)}
                    />
                  ) : null}
                </Card>
              </View>
            ) : null}

            {important.length ? (
              <View onLayout={anchor('Key points')}>
                <Card style={{ borderRadius: 20, borderWidth: 1 }}>
                  <IllustratedHeading
                    kind="points"
                    title="Important points"
                    subtitle="From the tender documents"
                  />
                  {important.map((sp, i) => (
                    <View
                      key={sp.point + i}
                      style={{
                        flexDirection: 'row',
                        gap: 10,
                        paddingTop: 12,
                        borderTopWidth: 1,
                        borderColor: colors.border,
                      }}
                    >
                      <View
                        style={{
                          width: 26,
                          height: 26,
                          borderRadius: 13,
                          backgroundColor: colors.primarySubtle,
                          alignItems: 'center',
                          justifyContent: 'center',
                        }}
                      >
                        <AppText tone="accent" variant="label">
                          {i + 1}
                        </AppText>
                      </View>
                      <View style={{ flex: 1 }}>
                        <AppText>{sp.point}</AppText>
                        <EvidenceToggle ids={sp.evidence_ids} evidence={evidence} />
                      </View>
                    </View>
                  ))}
                </Card>
              </View>
            ) : null}
            <View
              testID="detail-items"
              onLayout={anchor('Items')}
              style={{ gap: 12, display: itemGroups.length ? 'flex' : 'none' }}
            >
              {itemGroups.length > 1 ? (
                <AppText variant="callout" tone="secondary">
                  These lists can cover the same order. Compare quantities before quoting.
                </AppText>
              ) : null}
              {itemGroups.map(({ title, items }) => (
                <Card key={title}>
                  <IllustratedHeading kind="items" title={title} />
                  {items.slice(0, rowsShown).map((item, i) => (
                    <Fact
                      key={`${item.name}-${i}`}
                      label={item.source === 'boq' ? 'Schedule item' : 'Item'}
                      value={[
                        item.name,
                        item.quantity !== null
                          ? item.quantity.toLocaleString('en-IN', { maximumFractionDigits: 6 }) +
                            (item.unit ? ' ' + item.unit : '')
                          : null,
                        item.delivery_days != null
                          ? 'Delivery in ' +
                            item.delivery_days +
                            (item.delivery_days === 1 ? ' day' : ' days')
                          : null,
                      ]
                        .filter(Boolean)
                        .join(' · ')}
                      ids={item.evidence_ids}
                      evidence={evidence}
                    />
                  ))}
                  {items.length > rowsShown ? (
                    <AppButton
                      label="Show more items"
                      kind="ghost"
                      onPress={() => setRowsShown((n) => n + 20)}
                    />
                  ) : null}
                </Card>
              ))}
            </View>
            {detail.places.length > 0 ? (
              <View onLayout={anchor('Delivery')}>
                <Card>
                  <IllustratedHeading kind="delivery" title="Delivery places" />
                  {detail.places.map((p, i) => (
                    <Fact
                      key={`${p.city}-${i}`}
                      label="Place"
                      value={[p.city, p.state, p.pincode].filter(Boolean).join(', ')}
                      ids={p.evidence_ids}
                      evidence={evidence}
                    />
                  ))}
                </Card>
              </View>
            ) : null}

            {detail.attachments.length > 0 ? (
              <View onLayout={anchor('Files')}>
                <Card>
                  <IllustratedHeading kind="documents" title="Documents" />
                  {detail.attachments.map((a) => (
                    <View key={a.file_id} style={{ gap: spacing.xxs }}>
                      <AppText variant="callout">
                        {a.file_name ?? (a.role === 'main' ? 'Main tender document' : 'Attachment')}
                      </AppText>
                      <AppText variant="caption" tone="secondary">
                        {[
                          a.file_type?.toUpperCase(),
                          a.page_count !== null ? `${a.page_count} pages` : null,
                          a.ocr_page_count ? `${a.ocr_page_count} read by OCR` : null,
                        ]
                          .filter(Boolean)
                          .join(' · ')}
                      </AppText>
                      <AppButton
                        kind="ghost"
                        icon="open-outline"
                        label="Open original"
                        onPress={() => openUrl(a.original_url)}
                      />
                    </View>
                  ))}
                </Card>
              </View>
            ) : null}
          </>
        ) : null}
      </ScrollView>
      <View
        style={{
          paddingHorizontal: 18,
          paddingVertical: 8,
          width: '100%',
          maxWidth: 760,
          alignSelf: 'center',
        }}
      >
        {detail.main_pdf_url ? (
          <AppButton
            kind="ink"
            icon="open-outline"
            label="Open original tender PDF"
            onPress={() => openUrl(detail.main_pdf_url!)}
          />
        ) : null}
      </View>
    </SafeAreaView>
  );
}
