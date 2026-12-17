import { View } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import { READ_STATUS_LABELS, type ReadStatus } from '@onbusiness/shared-types';
import { useTheme } from '../theme';
import { AppText } from './ui';

const ICONS: Record<ReadStatus, keyof typeof Ionicons.glyphMap> = {
  not_read: 'ellipse-outline',
  queued: 'time-outline',
  fetching_pdf: 'cloud-download-outline',
  reading_attachments: 'documents-outline',
  ocr: 'scan-outline',
  analysing: 'sparkles-outline',
  ready: 'checkmark-circle',
  incomplete: 'alert-circle',
  retrying: 'refresh',
  failed: 'close-circle',
};

export function StatusPill({ status }: { status: ReadStatus }) {
  const { colors, radius, spacing } = useTheme();
  const tone =
    status === 'ready'
      ? { bg: colors.positiveSubtle, fg: colors.onPositiveSubtle }
      : status === 'incomplete' || status === 'retrying'
        ? { bg: colors.cautionSubtle, fg: colors.onCautionSubtle }
        : status === 'failed'
          ? { bg: colors.dangerSubtle, fg: colors.onDangerSubtle }
          : { bg: colors.primarySubtle, fg: colors.onPrimarySubtle };
  const label = READ_STATUS_LABELS[status];
  return (
    <View
      accessibilityLabel={`Status: ${label}`}
      style={{
        flexDirection: 'row',
        alignItems: 'center',
        alignSelf: 'flex-start',
        maxWidth: '100%',
        gap: spacing.xs,
        backgroundColor: tone.bg,
        borderRadius: radius.pill,
        paddingHorizontal: spacing.sm,
        paddingVertical: spacing.xxs,
      }}
    >
      <Ionicons name={ICONS[status]} size={14} color={tone.fg} importantForAccessibility="no" />
      <AppText variant="caption" style={{ color: tone.fg, fontWeight: '600', flexShrink: 1 }}>
        {label}
      </AppText>
    </View>
  );
}
