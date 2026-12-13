import { memo } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import { formatIst, type ReadStatus } from '@onbusiness/shared-types';
import { useTheme } from '../theme';
import { StatusPill } from './StatusPill';
import { AppText } from './ui';

export interface TenderRowData {
  bid_number: string;
  title: string;
  quantity: number | null;
  ministry: string | null;
  department: string | null;
  end_at: string | null;
  hybrid_score?: number;
  read_status?: ReadStatus;
}

function TenderRowImpl({
  tender,
  onPress,
  showStatus,
}: {
  tender: TenderRowData;
  onPress: (bidNumber: string) => void;
  showStatus: boolean;
}) {
  const { colors, spacing, minTouch } = useTheme();
  const buyer = [tender.ministry, tender.department].filter(Boolean).join(' · ');
  const score =
    tender.hybrid_score !== undefined ? `${Math.round(tender.hybrid_score * 100)}% match` : null;
  const parts = [
    tender.bid_number,
    tender.quantity !== null ? `Qty ${tender.quantity}` : null,
    score,
  ].filter(Boolean);
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${tender.title}. ${parts.join(', ')}. Closes ${formatIst(tender.end_at)}`}
      accessibilityHint="Opens tender detail"
      onPress={() => onPress(tender.bid_number)}
      style={({ pressed }) => ({
        minHeight: minTouch,
        paddingHorizontal: spacing.md,
        paddingVertical: spacing.md,
        backgroundColor: pressed ? colors.surfaceSunken : colors.surface,
        borderBottomWidth: StyleSheet.hairlineWidth,
        borderBottomColor: colors.border,
        gap: spacing.xs,
      })}
    >
      <AppText variant="headline" numberOfLines={3}>
        {tender.title}
      </AppText>
      <AppText variant="caption" tone="secondary">
        {parts.join('  ·  ')}
      </AppText>
      {buyer ? (
        <AppText variant="caption" tone="secondary" numberOfLines={2}>
          {buyer}
        </AppText>
      ) : null}
      <View
        style={{
          flexDirection: 'row',
          flexWrap: 'wrap',
          alignItems: 'center',
          gap: spacing.sm,
          marginTop: spacing.xxs,
        }}
      >
        <AppText variant="caption" tone="secondary">
          Closes {formatIst(tender.end_at)}
        </AppText>
        {showStatus && tender.read_status ? <StatusPill status={tender.read_status} /> : null}
      </View>
    </Pressable>
  );
}

export const TenderRow = memo(TenderRowImpl);
