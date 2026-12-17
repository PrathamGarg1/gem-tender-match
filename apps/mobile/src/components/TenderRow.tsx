import Ionicons from '@expo/vector-icons/Ionicons';
import { TenderArt } from './TenderArt';
import { Bookmark } from './Library';
import { memo } from 'react';
import { Pressable, View } from 'react-native';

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
  const { colors } = useTheme();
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
    <View
      style={{
        marginHorizontal: 16,
        marginBottom: 12,
        borderRadius: 20,
        backgroundColor: colors.surface,
        borderWidth: 1,
        borderColor: colors.border,
        overflow: 'hidden',
      }}
    >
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
          padding: 14,
          gap: 11,
          backgroundColor: pressed ? colors.primarySubtle : colors.surface,
        })}
      >
        <View style={{ flexDirection: 'row', alignItems: 'flex-start', gap: 11, paddingRight: 32 }}>
          <TenderArt title={tender.title} />
          <View style={{ flex: 1, gap: 4 }}>
            <AppText variant="caption" tone="secondary" style={{ fontVariant: ['tabular-nums'] }}>
              {tender.bid_number}
            </AppText>
            <AppText
              style={{ fontWeight: '700', fontSize: 17, lineHeight: 21, letterSpacing: -0.4 }}
              numberOfLines={3}
            >
              {tender.title}
            </AppText>
          </View>
        </View>
        {buyer ? (
          <AppText variant="callout" tone="secondary" numberOfLines={2}>
            {buyer}
          </AppText>
        ) : null}
        <View style={{ flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: 8 }}>
          {quantity ? (
            <View
              style={{
                paddingHorizontal: 10,
                paddingVertical: 4,
                borderRadius: 9,
                backgroundColor: colors.primarySubtle,
              }}
            >
              <AppText variant="label" style={{ color: colors.onPrimarySubtle }}>
                {quantity}
              </AppText>
            </View>
          ) : null}
          {showStatus &&
          tender.read_status &&
          !['not_read', 'failed', 'incomplete'].includes(tender.read_status) ? (
            <StatusPill status={tender.read_status} />
          ) : null}
        </View>
        <View
          style={{
            flexDirection: 'row',
            alignItems: 'center',
            gap: 6,
            paddingTop: 10,
            borderTopWidth: 1,
            borderColor: colors.border,
          }}
        >
          <Ionicons
            name="time-outline"
            size={17}
            color={urgent ? colors.danger : colors.textSecondary}
          />
          <AppText
            style={{ flex: 1, fontWeight: '500' }}
            variant="caption"
            tone={urgent ? 'danger' : 'secondary'}
          >
            {closes}
          </AppText>
          <AppText variant="label" tone="accent">
            Details
          </AppText>
          <Ionicons name="arrow-forward" size={16} color={colors.primary} />
        </View>
      </Pressable>
      <View style={{ position: 'absolute', right: 4, top: 4 }}>
        <Bookmark item={tender} />
      </View>
    </View>
  );
}
export const TenderRow = memo(TenderRowImpl);
