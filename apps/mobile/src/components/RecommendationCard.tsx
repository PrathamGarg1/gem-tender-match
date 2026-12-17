import { Bookmark } from './Library';
import { TenderArt } from './TenderArt';
import { View } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import type { LabelledRequirement, Recommendation } from '@onbusiness/api-client';
import { formatInr, formatIst } from '@onbusiness/shared-types';
import { useTheme } from '../theme';
import { AppButton, AppText, Banner, Card, ProgressBar } from './ui';

export function requirementText(req: LabelledRequirement | null | undefined): string {
  if (!req || req.status === 'absent') return 'Not stated';
  if (req.status === 'conflict') return `Conflicting values: ${req.value ?? 'see detail'}`;
  if (
    (req.key === 'emd_amount' || req.key.startsWith('emd_schedule_')) &&
    typeof req.normalized === 'number'
  )
    return formatInr(req.normalized);
  if (typeof req.normalized === 'boolean') return req.normalized ? 'Required' : 'Not required';
  if (req.key.includes('_relaxation') && typeof req.normalized === 'string') {
    const map: Record<string, string> = {
      complete: 'Full relaxation',
      partial: 'Partial relaxation',
      yes: 'Relaxation offered',
      none: 'No relaxation',
    };
    const value = map[req.normalized] ?? req.value ?? 'Not stated';
    if (req.key.endsWith('_experience')) return value + ' (experience)';
    if (req.key.endsWith('_turnover')) return value + ' (turnover)';
    return value;
  }
  if (typeof req.normalized === 'number') {
    if (req.key === 'epbg_percentage' || req.unit === '%') return `${req.normalized}%`;
    if (req.unit === 'lakh') return `₹${req.normalized} lakh`;
    if (req.unit === 'months' || req.unit === 'days' || req.unit === 'years') {
      return `${req.normalized} ${req.normalized === 1 ? req.unit.slice(0, -1) : req.unit}`;
    }
  }
  return req.value ?? 'Not stated';
}

function Fact({ label, value }: { label: string; value: string }) {
  const { spacing } = useTheme();
  return (
    <View style={{ flexDirection: 'row', justifyContent: 'space-between', gap: spacing.md }}>
      <AppText variant="caption" tone="secondary" style={{ flex: 1 }}>
        {label}
      </AppText>
      <AppText variant="caption" style={{ flex: 1, fontWeight: '600', textAlign: 'right' }}>
        {value}
      </AppText>
    </View>
  );
}

export function RecommendationCard({
  rec,
  limit,
  rank,
  rulesOnly = false,
  onOpen,
}: {
  rec: Recommendation;
  limit: number | null;
  rank: number;
  rulesOnly?: boolean;
  onOpen: (bid: string) => void;
}) {
  const { colors, spacing, radius } = useTheme();
  const required =
    rec.emd?.status === 'found' &&
    rec.emd.key === 'emd_amount' &&
    typeof rec.emd.normalized === 'number' &&
    rec.emd.normalized >= 0
      ? rec.emd.normalized
      : null;
  const within = required !== null && limit !== null && required <= limit;
  return (
    <Card style={{ borderWidth: 1, borderRadius: 22, padding: 15, gap: 14 }}>
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: 10 }}>
        <TenderArt title={rec.title} size={52} />
        <View style={{ flex: 1, gap: 4 }}>
          <AppText variant="caption" tone="secondary">
            {rec.bid_number}
          </AppText>
          <AppText
            variant="headline"
            style={{ fontWeight: '700', letterSpacing: -0.4 }}
            accessibilityRole="header"
          >
            {rec.title}
          </AppText>
        </View>
        <Bookmark item={rec} />
      </View>
      <View
        style={{
          borderRadius: radius.lg,
          backgroundColor: colors.primarySubtle,
          gap: 9,
          padding: 12,
        }}
      >
        <View style={{ flexDirection: 'row', gap: 8, alignItems: 'center' }}>
          <AppText
            accessibilityLabel={rulesOnly ? 'Result ' + rank : undefined}
            variant="label"
            style={{ flex: 1, color: colors.onPrimarySubtle }}
          >
            {'#' +
              rank +
              (rulesOnly
                ? ' in search order'
                : rec.strong_match && !rec.blockers.length
                  ? ' · Strong match'
                  : ' · Match score')}
          </AppText>
          {!rulesOnly ? (
            <AppText
              variant="headline"
              style={{ color: colors.onPrimarySubtle, fontWeight: '700' }}
            >
              {rec.fit_score + ' / 100'}
            </AppText>
          ) : null}
        </View>
        {!rulesOnly ? (
          <ProgressBar
            label={'Fit score ' + rec.fit_score + ' out of 100'}
            value={rec.fit_score / 100}
          />
        ) : null}
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 6 }}>
          <Ionicons name="time-outline" color={colors.onPrimarySubtle} size={16} />
          <AppText variant="caption" style={{ flex: 1, color: colors.onPrimarySubtle }}>
            {'Closes ' + formatIst(rec.end_at)}
          </AppText>
        </View>
      </View>
      {rec.blockers.length > 0 ? (
        <View
          style={{ backgroundColor: colors.dangerSubtle, borderRadius: 16, padding: 12, gap: 9 }}
        >
          <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
            <TenderArt kind="risks" size={36} />
            <AppText variant="label" tone="danger" style={{ flex: 1 }}>
              Possible disqualification risks
            </AppText>
          </View>
          {rec.blockers.map((blocker, i) => (
            <AppText key={i} variant="callout">
              {blocker}
            </AppText>
          ))}
        </View>
      ) : null}
      {required !== null && limit !== null ? (
        <View
          style={{
            backgroundColor: within ? colors.surface : colors.cautionSubtle,
            padding: 10,
            borderRadius: 14,
            gap: 7,
          }}
        >
          <View style={{ flexDirection: 'row', gap: 12, alignItems: 'center' }}>
            <TenderArt kind="limits" size={40} />
            <View style={{ flex: 1, gap: 3 }}>
              <AppText variant="caption" tone="secondary">
                Required EMD
              </AppText>
              <AppText variant="headline">{formatInr(required)}</AppText>
            </View>
            <View style={{ flex: 1, gap: 3, alignItems: 'flex-end' }}>
              <AppText variant="caption" tone="secondary">
                Your limit
              </AppText>
              <AppText variant="headline">{formatInr(limit)}</AppText>
            </View>
          </View>
          <AppText variant="label" tone={within ? 'accent' : 'danger'}>
            {required === limit
              ? 'At your EMD limit'
              : formatInr(Math.abs(required - limit)) +
                (within ? ' below' : ' above') +
                ' your EMD limit'}
          </AppText>
        </View>
      ) : null}
      {rec.headline && !rec.title.toLowerCase().includes(rec.headline.trim().toLowerCase()) ? (
        <AppText variant="body">{rec.headline}</AppText>
      ) : null}
      {rec.why.length > 0 ? (
        <View style={{ gap: spacing.xs }}>
          <AppText variant="label" tone={rulesOnly ? 'secondary' : 'positive'}>
            {rulesOnly ? 'What we checked' : 'Why it fits'}
          </AppText>
          {Array.from(new Set(rec.why))
            .slice(0, 3)
            .map((reason) => (
              <View key={reason} style={{ flexDirection: 'row', gap: spacing.sm }}>
                <Ionicons
                  name={rulesOnly ? 'document-text-outline' : 'checkmark'}
                  size={16}
                  color={rulesOnly ? colors.textSecondary : colors.positive}
                  importantForAccessibility="no"
                />
                <AppText variant="callout" style={{ flex: 1 }}>
                  {reason}
                </AppText>
              </View>
            ))}
        </View>
      ) : null}
      {rec.cautions.length > 0 ? (
        <Banner tone="caution" title="Check before bidding" message={rec.cautions.join('\n')} />
      ) : null}
      <View
        style={{
          gap: spacing.sm,
          borderTopWidth: 1,
          borderColor: colors.border,
          paddingTop: spacing.md,
        }}
      >
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 8 }}>
          <TenderArt kind="eligibility" size={32} />
          <AppText variant="headline">Eligibility</AppText>
        </View>
        {required === null || limit === null ? (
          <Fact label="Earnest money (EMD)" value={requirementText(rec.emd)} />
        ) : null}
        <Fact label="Guarantee (ePBG)" value={requirementText(rec.epbg)} />
        <Fact label="Startup relaxation" value={requirementText(rec.startup_relaxation)} />
        <Fact label="MSE relaxation" value={requirementText(rec.mse_relaxation)} />
      </View>
      <AppButton
        kind="primary"
        style={{ borderRadius: 14 }}
        icon="document-text-outline"
        label="Open tender detail"
        onPress={() => onOpen(rec.bid_number)}
      />
    </Card>
  );
}
