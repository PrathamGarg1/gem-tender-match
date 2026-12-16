import { productColors } from '@onbusiness/design-tokens';
import { useEffect, useRef, type ReactNode } from 'react';
import {
  ActivityIndicator,
  Animated,
  Pressable,
  StyleSheet,
  Text,
  View,
  type StyleProp,
  type TextProps,
  type ViewStyle,
} from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import type { ColorTokens } from '@onbusiness/design-tokens';
import { useReducedMotion, useTheme } from '../theme';

type Variant = 'display' | 'title' | 'headline' | 'body' | 'callout' | 'caption' | 'label';
type Tone = 'primary' | 'secondary' | 'accent' | 'positive' | 'caution' | 'danger' | 'inverse';

export function AppText({
  variant = 'body',
  tone = 'primary',
  style,
  ...rest
}: TextProps & { variant?: Variant; tone?: Tone }) {
  const { colors, type } = useTheme();
  const color: Record<Tone, string> = {
    primary: colors.textPrimary,
    secondary: colors.textSecondary,
    accent: colors.primary,
    positive: colors.onPositiveSubtle,
    caution: colors.onCautionSubtle,
    danger: colors.onDangerSubtle,
    inverse: colors.textInverse,
  };
  const t = type[variant];
  return (
    <Text
      {...rest}
      style={[
        {
          fontSize: t.fontSize,
          lineHeight: t.lineHeight,
          fontWeight: t.fontWeight as '400' | '600' | '700',
          color: color[tone],
        },
        style,
      ]}
    />
  );
}

type ButtonKind = 'ink' | 'primary' | 'positive' | 'secondary' | 'danger' | 'ghost';

function buttonColors(kind: ButtonKind, c: ColorTokens) {
  switch (kind) {
    case 'ink':
      return {
        bg: productColors.ink,
        pressed: productColors.inkPressed,
        fg: productColors.paper,
        border: productColors.ink,
      };
    case 'primary':
      return { bg: c.primary, pressed: c.primaryPressed, fg: c.onPrimary, border: c.primary };
    case 'positive':
      return { bg: c.positive, pressed: c.positivePressed, fg: c.onPositive, border: c.positive };
    case 'danger':
      return { bg: c.danger, pressed: c.dangerPressed, fg: c.onDanger, border: c.danger };
    case 'secondary':
      return { bg: c.surface, pressed: c.surfaceSunken, fg: c.textPrimary, border: c.borderStrong };
    case 'ghost':
      return { bg: 'transparent', pressed: c.primarySubtle, fg: c.primary, border: 'transparent' };
  }
}

export function AppButton({
  label,
  onPress,
  kind = 'primary',
  icon,
  disabled = false,
  busy = false,
  accessibilityHint,
  style,
  testID,
}: {
  label: string;
  onPress: () => void;
  kind?: ButtonKind;
  icon?: keyof typeof Ionicons.glyphMap;
  disabled?: boolean;
  busy?: boolean;
  accessibilityHint?: string;
  style?: StyleProp<ViewStyle>;
  testID?: string;
}) {
  const { colors, radius, spacing, minTouch } = useTheme();
  const palette = buttonColors(kind, colors);
  const inactive = disabled || busy;
  return (
    <Pressable
      testID={testID}
      accessibilityRole="button"
      accessibilityLabel={label}
      accessibilityHint={accessibilityHint}
      accessibilityState={{ disabled: inactive, busy }}
      disabled={inactive}
      onPress={onPress}
      style={({ pressed }) => [
        {
          minHeight: kind === 'ink' ? 56 : Math.max(minTouch, 48),
          paddingHorizontal: spacing.md,
          paddingVertical: spacing.sm,
          borderRadius: kind === 'ink' ? 36 : radius.md,

          borderWidth: 1,
          borderColor: inactive ? colors.disabledSurface : palette.border,
          backgroundColor: inactive
            ? colors.disabledSurface
            : pressed
              ? palette.pressed
              : palette.bg,
          flexDirection: kind === 'ink' ? 'row-reverse' : 'row',
          alignItems: 'center',
          justifyContent: 'center',
          gap: spacing.sm,
        },
        style,
      ]}
    >
      {busy ? (
        <ActivityIndicator color={colors.disabledText} />
      ) : icon ? (
        <Ionicons
          name={icon}
          size={20}
          color={inactive ? colors.disabledText : palette.fg}
          accessibilityElementsHidden
          importantForAccessibility="no"
        />
      ) : null}
      <AppText
        variant="label"
        style={{
          flexShrink: 1,
          textAlign: 'center',
          color: inactive ? colors.disabledText : palette.fg,
        }}
      >
        {label}
      </AppText>
    </Pressable>
  );
}

export function Card({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  const { colors, radius, spacing } = useTheme();
  return (
    <View
      style={[
        {
          backgroundColor: colors.surface,
          borderRadius: radius.lg,
          borderWidth: StyleSheet.hairlineWidth,
          borderColor: colors.border,
          padding: spacing.md,
          gap: spacing.sm,
        },
        style,
      ]}
    >
      {children}
    </View>
  );
}

type BannerTone = 'info' | 'caution' | 'danger' | 'positive';

export function Banner({
  tone,
  title,
  message,
  action,
  testID,
}: {
  tone: BannerTone;
  title?: string;
  message: string;
  action?: { label: string; onPress: () => void };
  testID?: string;
}) {
  const { colors, radius, spacing } = useTheme();
  const map = {
    info: { bg: colors.primarySubtle, fg: colors.onPrimarySubtle, icon: 'information-circle' },
    caution: { bg: colors.cautionSubtle, fg: colors.onCautionSubtle, icon: 'alert-circle' },
    danger: { bg: colors.dangerSubtle, fg: colors.onDangerSubtle, icon: 'close-circle' },
    positive: { bg: colors.positiveSubtle, fg: colors.onPositiveSubtle, icon: 'checkmark-circle' },
  } as const;
  const m = map[tone];
  return (
    <View
      testID={testID}
      accessibilityRole={tone === 'danger' ? 'alert' : 'summary'}
      style={{
        backgroundColor: m.bg,
        borderRadius: radius.md,
        padding: spacing.md,
        gap: spacing.sm,
      }}
    >
      <View style={{ flexDirection: 'row', gap: spacing.sm, alignItems: 'flex-start' }}>
        <Ionicons name={m.icon} size={20} color={m.fg} importantForAccessibility="no" />
        <View style={{ flex: 1, gap: spacing.xs }}>
          {title ? (
            <AppText variant="label" style={{ color: m.fg }}>
              {title}
            </AppText>
          ) : null}
          <AppText variant="callout" style={{ color: m.fg }}>
            {message}
          </AppText>
        </View>
      </View>
      {action ? <AppButton label={action.label} kind="secondary" onPress={action.onPress} /> : null}
    </View>
  );
}

export function Skeleton({ lines = 3, testID }: { lines?: number; testID?: string }) {
  const { colors, radius, spacing, motion } = useTheme();
  const reduced = useReducedMotion();
  const opacity = useRef(new Animated.Value(1)).current;
  useEffect(() => {
    if (reduced) return;
    const loop = Animated.loop(
      Animated.sequence([
        Animated.timing(opacity, {
          toValue: 0.5,
          duration: motion.slow * 2,
          useNativeDriver: true,
        }),
        Animated.timing(opacity, { toValue: 1, duration: motion.slow * 2, useNativeDriver: true }),
      ]),
    );
    loop.start();
    return () => loop.stop();
  }, [opacity, reduced, motion.slow]);
  return (
    <Animated.View
      testID={testID}
      accessibilityLabel="Loading"
      accessibilityRole="progressbar"
      style={{ opacity, gap: spacing.sm, padding: spacing.md }}
    >
      {Array.from({ length: lines }, (_, i) => (
        <View
          key={i}
          style={{
            height: 16,
            width: `${90 - (i % 3) * 20}%`,
            borderRadius: radius.sm,
            backgroundColor: colors.skeleton,
          }}
        />
      ))}
    </Animated.View>
  );
}

export function ProgressBar({ value, label }: { value: number; label: string }) {
  const { colors, radius, motion } = useTheme();
  const reduced = useReducedMotion();
  const clamped = Math.max(0, Math.min(1, value));
  const width = useRef(new Animated.Value(clamped)).current;
  const shown = useRef(clamped);
  useEffect(() => {
    if (shown.current === clamped) return;
    shown.current = clamped;
    if (reduced) {
      width.setValue(clamped);
      return;
    }
    Animated.timing(width, {
      toValue: clamped,
      duration: motion.standard,
      useNativeDriver: false,
    }).start();
  }, [clamped, reduced, width, motion.standard]);
  return (
    <View
      accessibilityRole="progressbar"
      accessibilityLabel={label}
      accessibilityValue={{ min: 0, max: 100, now: Math.round(clamped * 100) }}
      style={{
        height: 8,
        borderRadius: radius.pill,
        backgroundColor: colors.surfaceSunken,
        overflow: 'hidden',
      }}
    >
      <Animated.View
        style={{
          height: 8,
          borderRadius: radius.pill,
          backgroundColor: colors.positive,
          width: width.interpolate({ inputRange: [0, 1], outputRange: ['0%', '100%'] }),
        }}
      />
    </View>
  );
}

export function SectionTitle({ children }: { children: string }) {
  const { spacing } = useTheme();
  return (
    <AppText variant="headline" accessibilityRole="header" style={{ marginTop: spacing.sm }}>
      {children}
    </AppText>
  );
}
