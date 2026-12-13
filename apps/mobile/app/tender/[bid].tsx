import { useCallback, useEffect, useMemo, useState } from 'react';
import { ScrollView, View } from 'react-native';
import { useLocalSearchParams } from 'expo-router';
import * as WebBrowser from 'expo-web-browser';
import { ApiClientError, type EvidenceReference, type TenderDetail } from '@onbusiness/api-client';
import { friendlyError, formatIst, READ_STATUS_LABELS } from '@onbusiness/shared-types';
import { useApi } from '../../src/api';
import { requirementText } from '../../src/components/RecommendationCard';
import { StatusPill } from '../../src/components/StatusPill';
import { AppButton, AppText, Banner, Card, SectionTitle, Skeleton } from '../../src/components/ui';
import { decodeBid } from '../../src/format';
import { useTheme } from '../../src/theme';

function openUrl(url: string) {
  void WebBrowser.openBrowserAsync(url);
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

function fileStatus(status: string, code: string | null): string {
  if (status === 'extracted') return 'Read';
  if (status === 'ocr_incomplete') return 'Partly read: some scanned pages unreadable';
  if (status === 'unsupported') return 'File type not supported, open it yourself';
  return `Could not be read${code ? ` (${code.replace(/_/g, ' ')})` : ''}`;
}

const HEADER_KEYS = new Set(['emd_amount']);

export default function TenderDetailScreen() {
  const api = useApi();
  const { spacing } = useTheme();
  const params = useLocalSearchParams<{ bid: string }>();
  const bid = decodeBid(params.bid);
  const [detail, setDetail] = useState<TenderDetail | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setDetail(await api.tender(bid));
    } catch (e) {
      setError(friendlyError(e instanceof ApiClientError ? e.code : undefined));
    }
  }, [api, bid]);

  useEffect(() => {
    void load();
  }, [load]);

  const evidence = useMemo(
    () => new Map((detail?.evidence ?? []).map((e) => [e.evidence_id, e])),
    [detail],
  );

  if (error) {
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
  const emd = detail.requirements.find((r) => r.key === 'emd_amount');
  const read = detail.read_status === 'ready' || detail.read_status === 'incomplete';
  const place = detail.places[0];
  const items = detail.items.length > 0 ? detail.items : detail.boq_rows;
  const flags = detail.flags;
  const flagMessages = [
    flags.stale
      ? 'The tender listing changed since this reading. A fresh reading will replace it when the tender is analysed again.'
      : null,
    flags.ocr_incomplete
      ? 'Some scanned pages could not be read. Facts on those pages are missing.'
      : null,
    flags.source_incomplete ? 'Some attachments could not be downloaded or read.' : null,
    flags.model_incomplete
      ? 'Items, places and special points could not be summarised. Labelled facts are still shown.'
      : null,
    flags.model_input_truncated
      ? 'The documents were very long; only part of them was summarised.'
      : null,
  ].filter((m): m is string => m !== null);

  return (
    <ScrollView
      testID="detail-scroll"
      contentContainerStyle={{ padding: spacing.md, gap: spacing.md, paddingBottom: spacing.xxl }}
    >
      <Card>
        <AppText variant="caption" tone="secondary" selectable>
          {s.bid_number}
        </AppText>
        <AppText variant="title" accessibilityRole="header">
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
        <AppText variant="callout">{`Closes ${formatIst(s.end_at)}`}</AppText>
        {emd ? <AppText variant="callout">{`EMD ${requirementText(emd)}`}</AppText> : null}
        <View
          style={{ flexDirection: 'row', alignItems: 'center', gap: spacing.sm, flexWrap: 'wrap' }}
        >
          <StatusPill status={detail.read_status} />
          {detail.checked_at ? (
            <AppText
              variant="caption"
              tone="secondary"
            >{`Checked ${formatIst(detail.checked_at)}`}</AppText>
          ) : null}
        </View>
        {detail.main_pdf_url ? (
          <AppButton
            kind="secondary"
            icon="open-outline"
            label="Open original tender PDF"
            onPress={() => openUrl(detail.main_pdf_url!)}
          />
        ) : null}
      </Card>

      {!read ? (
        <Banner
          testID="not-read"
          tone="info"
          title={READ_STATUS_LABELS[detail.read_status]}
          message="Documents for this tender are read when it is part of an analysis. Listing details are shown meanwhile."
        />
      ) : null}
      {flagMessages.map((m) => (
        <Banner key={m} tone="caution" message={m} />
      ))}
      {detail.conflicts.map((c) => (
        <Banner
          key={c.field}
          tone="caution"
          title="Sources disagree"
          message={`${c.field}: ${c.values.join(' vs ')}`}
        />
      ))}
      {detail.warnings.length > 0 ? (
        <Banner tone="caution" message={detail.warnings.join('\n')} />
      ) : null}

      {items.length > 0 ? (
        <Card>
          <SectionTitle>Items and quantities</SectionTitle>
          {items.map((item, i) => (
            <Fact
              key={`${item.name}-${i}`}
              label={item.source === 'boq' ? 'From bill of quantities' : 'Item'}
              value={`${item.name}${item.quantity !== null ? ` · ${item.quantity}${item.unit ? ` ${item.unit}` : ''}` : ''}`}
              ids={item.evidence_ids}
              evidence={evidence}
            />
          ))}
        </Card>
      ) : null}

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

      {detail.requirements.length > 0 ? (
        <Card>
          <SectionTitle>Eligibility and labelled requirements</SectionTitle>
          {detail.requirements
            .filter((r) => !HEADER_KEYS.has(r.key) || r.status !== 'absent')
            .map((r) => (
              <Fact
                key={r.key}
                label={r.label}
                value={requirementText(r)}
                ids={r.evidence_ids}
                evidence={evidence}
                conflict={r.status === 'conflict'}
              />
            ))}
        </Card>
      ) : null}

      {detail.special.length > 0 ? (
        <Card>
          <SectionTitle>Special and rejection-critical points</SectionTitle>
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
                  a.ocr_failed_count ? `${a.ocr_failed_count} unreadable` : null,
                  fileStatus(a.read_status, a.error_code),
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
    </ScrollView>
  );
}
