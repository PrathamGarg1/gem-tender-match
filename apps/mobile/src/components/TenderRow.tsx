import { memo } from 'react';
import { Pressable, View } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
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
  read_status?: ReadStatus;
}

function TenderRowImpl({
  tender,
  onPress,
  showStatus,
  position,
}: {
  tender: TenderRowData;
  onPress: (bidNumber: string) => void;
  showStatus: boolean;
  position?: number;
}) {
  const { colors, spacing, radius } = useTheme();
  const buyer = [...new Set([tender.ministry, tender.department].filter(Boolean))].join(' · ');
  const quantity = tender.quantity == null ? '' : 'Qty ' + tender.quantity.toLocaleString('en-IN');
  const remaining = tender.end_at ? Date.parse(tender.end_at) - Date.now() : NaN;
  const urgent = remaining <= 86400000;
  const closes = !Number.isFinite(remaining)
    ? 'Closing date not listed'
    : remaining <= 0
      ? 'Closed'
      : 'Closes ' + formatIst(tender.end_at);
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={[
        position ? 'Result ' + position : null,
        tender.title,
        buyer,
        quantity,
        closes,
        tender.bid_number,
      ]
        .filter(Boolean)
        .join('. ')}
      accessibilityHint="Opens tender details and source documents"
      onPress={() => onPress(tender.bid_number)}
      style={({ pressed }) => ({
        padding: spacing.md,
        marginHorizontal: spacing.md,
        marginBottom: 12,
        backgroundColor: pressed ? colors.surfaceSunken : colors.surface,
        borderRadius: radius.lg,
        borderWidth: 1,
        borderColor: pressed ? colors.primary : colors.border,
        gap: 10,
      })}
    >
      <View style={{ flexDirection: 'row', alignItems: 'center', gap: spacing.sm }}>
        {position ? (
          <AppText variant="label" tone="accent">
            {'#' + position}
          </AppText>
        ) : null}
        <AppText
          variant="caption"
          tone="secondary"
          style={{ flex: 1, fontVariant: ['tabular-nums'], fontWeight: '500' }}
        >
          {tender.bid_number}
        </AppText>
        {quantity ? (
          <AppText
            variant="caption"
            style={{
              fontWeight: '600',
              paddingHorizontal: spacing.sm,
              paddingVertical: spacing.xs,
              backgroundColor: colors.primarySubtle,
              color: colors.onPrimarySubtle,
              borderRadius: radius.sm,
              maxWidth: '44%',
            }}
          >
            {quantity}
          </AppText>
        ) : null}
      </View>
      <AppText variant="headline" numberOfLines={3} style={{ fontWeight: '700' }}>
        {tender.title}
      </AppText>
      {buyer ? (
        <View style={{ flexDirection: 'row', gap: spacing.sm, alignItems: 'flex-start' }}>
          <Ionicons
            name="business-outline"
            size={16}
            color={colors.textSecondary}
            importantForAccessibility="no"
          />
          <AppText variant="caption" tone="secondary" style={{ flex: 1 }} numberOfLines={2}>
            {buyer}
          </AppText>
        </View>
      ) : null}
      <View
        style={{
          flexDirection: 'row',
          alignItems: 'center',
          gap: spacing.sm,
          borderTopWidth: 1,
          borderColor: colors.border,
          paddingTop: 10,
        }}
      >
        <Ionicons
          name="time-outline"
          color={urgent ? colors.caution : colors.textSecondary}
          size={17}
          importantForAccessibility="no"
        />
        <AppText
          variant="caption"
          style={{
            flex: 1,
            fontWeight: '500',
            color: urgent ? colors.caution : colors.textSecondary,
          }}
        >
          {closes}
        </AppText>
        <Ionicons
          name="chevron-forward"
          color={colors.primary}
          size={18}
          importantForAccessibility="no"
        />
      </View>
      {showStatus &&
      tender.read_status &&
      !['not_read', 'incomplete', 'failed'].includes(tender.read_status) ? (
        <StatusPill status={tender.read_status} />
      ) : null}
    </Pressable>
  );
}

export const TenderRow = memo(TenderRowImpl);
