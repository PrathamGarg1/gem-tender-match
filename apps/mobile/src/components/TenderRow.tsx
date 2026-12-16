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
  const date = Number.isFinite(remaining) ? new Date(Date.parse(tender.end_at!) + 19800000) : null;
  return (
    <View
      style={{
        flexDirection: 'row',
        alignItems: 'flex-start',
        marginHorizontal: 18,
        paddingVertical: 15,
        borderBottomWidth: 1,
        borderBottomColor: colors.border,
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
          flex: 1,
          minHeight: 68,
          flexDirection: 'row',
          alignItems: 'flex-start',
          gap: 12,
          opacity: pressed ? 0.6 : 1,
        })}
      >
        {date && (
          <View
            style={{
              backgroundColor: colors.surfaceSunken,
              borderRadius: 13,
              width: 44,
              paddingVertical: 7,
              alignItems: 'center',
            }}
          >
            <AppText style={{ fontSize: 11, fontWeight: '600', lineHeight: 14 }}>
              {
                [
                  'JAN',
                  'FEB',
                  'MAR',
                  'APR',
                  'MAY',
                  'JUN',
                  'JUL',
                  'AUG',
                  'SEP',
                  'OCT',
                  'NOV',
                  'DEC',
                ][date.getUTCMonth()]
              }
            </AppText>
            <AppText style={{ fontSize: 21, fontWeight: '700', lineHeight: 24 }}>
              {date.getUTCDate()}
            </AppText>
          </View>
        )}
        <View style={{ flex: 1, gap: 4 }}>
          <AppText
            style={{ fontSize: 17, lineHeight: 21, letterSpacing: -0.45, fontWeight: '600' }}
            numberOfLines={2}
          >
            {tender.title}
          </AppText>
          <AppText variant="caption" tone="secondary" numberOfLines={2}>
            {[buyer, quantity].filter(Boolean).join(' · ')}
          </AppText>
          <AppText variant="caption" tone={urgent ? 'caution' : 'secondary'}>
            {closes}
          </AppText>
          {showStatus && tender.read_status && tender.read_status !== 'not_read' && (
            <StatusPill status={tender.read_status} />
          )}
        </View>
      </Pressable>
      <Bookmark item={tender} />
    </View>
  );
}
export const TenderRow = memo(TenderRowImpl);
