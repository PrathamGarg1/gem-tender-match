import { View } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import type { LabelledRequirement, Recommendation } from '@onbusiness/api-client';
import { formatInr, formatIst } from '@onbusiness/shared-types';
import { useTheme } from '../theme';
import { AppButton, AppText, Banner, Card } from './ui';

export function requirementText(req: LabelledRequirement | null | undefined): string {
  if (!req || req.status === 'absent') return 'Not stated';
  if (req.status === 'conflict') return `Conflicting values: ${req.value ?? 'see detail'}`;
  if (req.key === 'emd_amount' && typeof req.normalized === 'number')
    return formatInr(req.normalized);
  if (typeof req.normalized === 'boolean') return req.normalized ? 'Required' : 'Not required';
  if (req.key.endsWith('relaxation') && typeof req.normalized === 'string') {
    const map: Record<string, string> = {
      complete: 'Full relaxation',
      partial: 'Partial relaxation',
      yes: 'Relaxation offered',
      none: 'No relaxation',
    };
    return map[req.normalized] ?? req.value ?? 'Not stated';
  }
  if (req.key === 'epbg_percentage' && typeof req.normalized === 'number')
    return `${req.normalized}%`;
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
  rank,
  onOpen,
}: {
  rec: Recommendation;
  rank: number;
  onOpen: (bid: string) => void;
}) {
  const { colors, spacing, radius } = useTheme();
  return (
    <Card>
      <View style={{ flexDirection: 'row', alignItems: 'flex-start', gap: spacing.md }}>
        <View
          accessibilityLabel={`Fit score ${rec.fit_score} out of 100`}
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
            {rec.fit_score}
          </AppText>
          <AppText
            variant="caption"
            style={{ color: rec.strong_match ? colors.onPositiveSubtle : colors.onPrimarySubtle }}
          >
            fit
          </AppText>
        </View>
        <View style={{ flex: 1, gap: spacing.xs }}>
          <AppText variant="caption" tone="secondary">
            {`#${rank}  ·  ${rec.bid_number}${rec.strong_match ? '  ·  Strong match' : ''}`}
          </AppText>
          <AppText variant="headline" accessibilityRole="header">
            {rec.title}
          </AppText>
        </View>
      </View>
      <AppText variant="body">{rec.headline}</AppText>
      {rec.why.length > 0 ? (
        <View style={{ gap: spacing.xs }}>
          {rec.why.slice(0, 3).map((reason) => (
            <View key={reason} style={{ flexDirection: 'row', gap: spacing.sm }}>
              <Ionicons
                name="checkmark"
                size={16}
                color={colors.positive}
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
        <Banner tone="danger" title="Blockers" message={rec.blockers.join('\n')} />
      ) : null}
      {rec.cautions.length > 0 ? (
        <Banner tone="caution" title="Check before bidding" message={rec.cautions.join('\n')} />
      ) : null}
      {rec.warnings.length > 0 ? (
        <Banner tone="caution" title="Incomplete reading" message={rec.warnings.join('\n')} />
      ) : null}
      <View style={{ gap: spacing.xs }}>
        <Fact label="EMD" value={requirementText(rec.emd)} />
        <Fact label="ePBG" value={requirementText(rec.epbg)} />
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
