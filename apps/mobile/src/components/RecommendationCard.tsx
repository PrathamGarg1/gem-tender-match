import { Bookmark } from './Library';
import { Rise } from './Tour';
import { View } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import type { LabelledRequirement, Recommendation } from '@onbusiness/api-client';
import { formatInr, formatIst } from '@onbusiness/shared-types';
import { useTheme } from '../theme';
import { AppButton, AppText, Banner, Card } from './ui';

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
      <AppText variant="caption" tone="secondary">
        {label}
      </AppText>
      <AppText variant="caption" style={{ flexShrink: 1, textAlign: 'right' }}>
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
    <Card style={{ borderWidth: 0, padding: 6, backgroundColor: 'transparent' }}>
      <View style={{ flexDirection: 'row', alignItems: 'flex-start', gap: spacing.md }}>
        <View
          accessibilityLabel={
            rulesOnly ? `Result ${rank}` : `Fit score ${rec.fit_score} out of 100`
          }
          style={{
            minWidth: 56,
            paddingVertical: spacing.xs,
            borderRadius: radius.md,
            alignItems: 'center',
            backgroundColor: rec.strong_match ? colors.positiveSubtle : colors.primarySubtle,
          }}
        >
          <AppText
            variant="title"
            style={{ color: rec.strong_match ? colors.onPositiveSubtle : colors.onPrimarySubtle }}
          >
            {rulesOnly ? '#' + rank : rec.fit_score}
          </AppText>
          <AppText
            variant="caption"
            style={{ color: rec.strong_match ? colors.onPositiveSubtle : colors.onPrimarySubtle }}
          >
            {rulesOnly ? 'result' : '/ 100'}
          </AppText>
        </View>
        <View style={{ flex: 1, gap: spacing.xs }}>
          <AppText variant="caption" tone="secondary">
            {(rulesOnly ? '' : '#' + rank + '  ·  ') + rec.bid_number}
          </AppText>
          <AppText variant="headline" accessibilityRole="header">
            {rec.title}
          </AppText>
          {rec.strong_match && !rulesOnly ? (
            <AppText variant="caption" tone="positive" style={{ fontWeight: '700' }}>
              Strong match
            </AppText>
          ) : null}
        </View>
        <Bookmark item={rec} />
      </View>
      {required !== null && limit !== null ? (
        <Rise>
          <View
            style={{
              backgroundColor: within ? colors.primarySubtle : colors.cautionSubtle,
              padding: 15,
              borderRadius: 18,
              gap: 9,
            }}
          >
            <View style={{ flexDirection: 'row', gap: 10, alignItems: 'baseline' }}>
              <View style={{ flex: 1, gap: 4 }}>
                <AppText variant="caption">Required EMD</AppText>
                <AppText variant="title">{formatInr(required)}</AppText>
              </View>
              <View style={{ alignItems: 'flex-end', gap: 4 }}>
                <AppText variant="caption">Your limit</AppText>
                <AppText variant="label">{formatInr(limit)}</AppText>
              </View>
            </View>
            <View style={{ flexDirection: 'row', gap: 2 }}>
              {Array.from({ length: 32 }, (_, i) => (
                <View
                  key={i}
                  style={{
                    height: 21,
                    flex: 1,
                    borderRadius: 3,
                    backgroundColor:
                      i < Math.round((required * 32) / Math.max(1, limit))
                        ? within
                          ? colors.primary
                          : colors.danger
                        : colors.borderStrong,
                    opacity: i < Math.round((required * 32) / Math.max(1, limit)) ? 1 : 0.24,
                  }}
                />
              ))}
            </View>
            <AppText variant="label" tone={within ? 'accent' : 'danger'}>
              {required === limit
                ? 'At your EMD limit'
                : formatInr(Math.abs(required - limit)) +
                  (within ? ' below' : ' above') +
                  ' your EMD limit'}
            </AppText>
          </View>
        </Rise>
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
      {rec.blockers.length > 0 ? (
        <Banner
          tone="danger"
          title="Possible disqualification risks"
          message={rec.blockers.join('\n')}
        />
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
        <Fact label="Earnest money (EMD)" value={requirementText(rec.emd)} />
        <Fact label="Guarantee (ePBG)" value={requirementText(rec.epbg)} />
        <Fact label="Startup relaxation" value={requirementText(rec.startup_relaxation)} />
        <Fact label="MSE relaxation" value={requirementText(rec.mse_relaxation)} />
        <Fact label="Closes" value={formatIst(rec.end_at)} />
      </View>
      <AppButton
        kind="secondary"
        icon="document-text-outline"
        label="Open tender detail"
        onPress={() => onOpen(rec.bid_number)}
      />
    </Card>
  );
}
