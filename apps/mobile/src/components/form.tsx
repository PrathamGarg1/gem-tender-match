import { Pressable, TextInput, View, type TextInputProps } from 'react-native';
import { useTheme } from '../theme';
import { AppText } from './ui';

export function Field({
  label,
  help,
  error,
  ...input
}: TextInputProps & { label: string; help?: string; error?: string }) {
  const { colors, spacing, radius, type, minTouch } = useTheme();
  return (
    <View style={{ gap: spacing.xs }}>
      <AppText variant="label">{label}</AppText>
      {help ? (
        <AppText variant="caption" tone="secondary">
          {help}
        </AppText>
      ) : null}
      <TextInput
        accessibilityLabel={label}
        accessibilityHint={help}
        placeholderTextColor={colors.textSecondary}
        {...input}
        style={{
          minHeight: input.multiline ? 86 : minTouch + 4,
          textAlignVertical: input.multiline ? 'top' : 'center',
          borderWidth: 1,
          borderColor: error ? colors.danger : colors.border,
          borderRadius: radius.md,
          paddingHorizontal: spacing.md,
          paddingVertical: spacing.sm,
          color: colors.textPrimary,
          backgroundColor: colors.surface,
          fontSize: type.body.fontSize,
        }}
      />
      {error ? (
        <AppText variant="caption" tone="danger" accessibilityRole="alert">
          {error}
        </AppText>
      ) : null}
    </View>
  );
}

export type Tri = boolean | null;

const TRI_OPTIONS: { value: Tri; label: string }[] = [
  { value: true, label: 'Yes' },
  { value: false, label: 'No' },
  { value: null, label: 'Not sure' },
];

export function TriChoice({
  label,
  value,
  onChange,
  testID,
}: {
  label: string;
  value: Tri;
  onChange: (value: Tri) => void;
  testID?: string;
}) {
  const { colors, spacing, radius, minTouch } = useTheme();
  return (
    <View style={{ gap: spacing.xs }} accessibilityRole="radiogroup" accessibilityLabel={label}>
      <AppText variant="label">{label}</AppText>
      <View style={{ flexDirection: 'row', gap: spacing.sm }}>
        {TRI_OPTIONS.map((opt) => {
          const selected = opt.value === value;
          return (
            <Pressable
              key={opt.label}
              testID={testID ? `${testID}-${opt.label}` : undefined}
              accessibilityRole="radio"
              accessibilityLabel={`${label}: ${opt.label}`}
              accessibilityState={{ selected, checked: selected }}
              aria-checked={selected}
              onPress={() => onChange(opt.value)}
              style={({ pressed }) => ({
                flex: 1,
                minHeight: Math.max(minTouch, 48),
                alignItems: 'center',
                justifyContent: 'center',
                borderRadius: radius.md,
                borderWidth: 1,
                borderColor: selected ? colors.primary : colors.borderStrong,
                backgroundColor: selected
                  ? colors.primarySubtle
                  : pressed
                    ? colors.surfaceSunken
                    : colors.surface,
              })}
            >
              <AppText
                variant="label"
                style={{ color: selected ? colors.onPrimarySubtle : colors.textPrimary }}
              >
                {opt.label}
              </AppText>
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}

export function Chip({
  label,
  selected,
  onPress,
}: {
  label: string;
  selected: boolean;
  onPress: () => void;
}) {
  const { colors, spacing, radius, minTouch } = useTheme();
  return (
    <Pressable
      accessibilityRole="checkbox"
      accessibilityLabel={label}
      accessibilityState={{ checked: selected }}
      onPress={onPress}
      style={({ pressed }) => ({
        minHeight: Math.max(minTouch, 48),
        justifyContent: 'center',
        maxWidth: '100%',
        paddingHorizontal: spacing.md,
        borderRadius: radius.pill,
        borderWidth: 1,
        borderColor: selected ? colors.primary : colors.border,
        backgroundColor: selected
          ? colors.primarySubtle
          : pressed
            ? colors.surfaceSunken
            : colors.surface,
      })}
    >
      <AppText
        variant="callout"
        style={{ color: selected ? colors.onPrimarySubtle : colors.textPrimary }}
      >
        {label}
      </AppText>
    </Pressable>
  );
}

export function parseWholeNumber(text: string): number | null {
  const digits = text.replace(/[,\s₹]/g, '');
  if (!/^\d+$/.test(digits)) return null;
  const value = Number(digits);
  return Number.isSafeInteger(value) ? value : null;
}
