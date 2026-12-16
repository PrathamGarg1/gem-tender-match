import { Bookmark } from '../../src/components/Library';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ScrollView, View, RefreshControl, AppState } from 'react-native';
import { useLocalSearchParams } from 'expo-router';
import { openUrl } from '../../src/document';
import { SafeAreaView } from 'react-native-safe-area-context';
import { ApiClientError, type EvidenceReference, type TenderDetail } from '@onbusiness/api-client';
import { friendlyError, formatIst, READ_STATUS_LABELS } from '@onbusiness/shared-types';
import { useApi } from '../../src/api';
import { requirementText } from '../../src/components/RecommendationCard';
import { StatusPill } from '../../src/components/StatusPill';
import { AppButton, AppText, Banner, Card, SectionTitle, Skeleton } from '../../src/components/ui';
import { decodeBid } from '../../src/format';
import { useTheme } from '../../src/theme';

const KEY_TERMS = [
  'emd_amount',
  'emd_required',
  'epbg_percentage',
  'epbg_required',
  'epbg_duration_months',
  'min_turnover_lakh',
  'experience_years',
  'startup_relaxation',
  'startup_relaxation_experience',
  'startup_relaxation_turnover',
  'mse_relaxation',
  'mse_relaxation_experience',
  'mse_relaxation_turnover',
  'delivery_days',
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
}: {
  ids: string[];
  evidence: Map<string, EvidenceReference>;
}) {
  const { colors, spacing, radius } = useTheme();
  const [open, setOpen] = useState(false);
  const lines = ids.map((id) => evidence.get(id)).filter((e): e is EvidenceReference => Boolean(e));
  if (lines.length === 0) return null;
  return (
    <View style={{ gap: spacing.xs }}>
      <AppButton
        kind="ghost"
        icon={open ? 'chevron-up' : 'document-text-outline'}
        label={open ? 'Hide source lines' : `Show source (${lines.length})`}
        onPress={() => setOpen(!open)}
      />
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
  const { spacing } = useTheme();
  return (
    <View style={{ gap: spacing.xxs }}>
      <AppText variant="caption" tone="secondary">
        {label}
      </AppText>
      <AppText variant="body" tone={conflict ? 'caution' : 'primary'}>
        {value}
      </AppText>
      <EvidenceToggle ids={ids} evidence={evidence} />
    </View>
  );
}

export default function TenderDetailScreen() {
  const api = useApi();
  const { spacing } = useTheme();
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
  return (
    <SafeAreaView style={{ flex: 1 }} edges={['bottom', 'left', 'right']}>
      <ScrollView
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
        <Card style={{ padding: 2, borderWidth: 0, backgroundColor: 'transparent' }}>
          <View style={{ flexDirection: 'row', alignItems: 'center' }}>
            <AppText variant="label" tone="accent" style={{ flex: 1 }} selectable>
              {s.bid_number}
            </AppText>
            <Bookmark item={s} />
          </View>
          <AppText
            style={{ fontSize: 29, lineHeight: 32, letterSpacing: -1.35, fontWeight: '700' }}
            accessibilityRole="header"
          >
            {s.title}
          </AppText>
          <AppText variant="callout" tone="secondary">
            {[
              s.quantity !== null ? `Quantity ${s.quantity}` : null,
              [s.ministry, s.department].filter(Boolean).join(' · ') || null,
              place ? `${place.city}, ${place.state}` : null,
            ]
              .filter(Boolean)
              .join('\n')}
          </AppText>
          <AppText variant="label">
            {s.end_at
              ? (s.is_open ? 'Closes ' : 'Closed ') + formatIst(s.end_at)
              : 'Closing date not listed'}
          </AppText>
          {emd ? <AppText variant="callout">{`EMD ${requirementText(emd)}`}</AppText> : null}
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
        </Card>

        {!read && !flags.stale && detail.read_status === 'not_read' ? (
          <Banner
            testID="not-read"
            tone="info"
            title={READ_STATUS_LABELS[detail.read_status]}
            message="Documents for this tender are read when it is part of an analysis. Listing details are shown meanwhile."
          />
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
            {detail.special.length > 0 ? (
              <Card>
                <SectionTitle>Check before bidding</SectionTitle>
                {detail.special.map((sp, i) => (
                  <Fact
                    key={`${i}-${sp.point}`}
                    label={sp.severity === 'rejection_risk' ? 'Rejection risk' : 'Important'}
                    value={sp.point}
                    ids={sp.evidence_ids}
                    evidence={evidence}
                    conflict={sp.severity === 'rejection_risk'}
                  />
                ))}
              </Card>
            ) : null}

            {itemGroups.length > 1 ? (
              <AppText variant="callout" tone="secondary">
                These lists can cover the same order. Compare quantities before quoting.
              </AppText>
            ) : null}
            {itemGroups.map(({ title, items }) => (
              <Card key={title}>
                <SectionTitle>{title}</SectionTitle>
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

            {detail.places.length > 0 ? (
              <Card>
                <SectionTitle>Delivery places</SectionTitle>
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
            ) : null}

            {facts.length > 0 ? (
              <Card>
                <SectionTitle>Eligibility and terms</SectionTitle>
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
            ) : null}

            {detail.attachments.length > 0 ? (
              <Card>
                <SectionTitle>Documents</SectionTitle>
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
