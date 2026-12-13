/**
 * Semantic design tokens shared by the mobile app and the admin dashboard.
 * Components must reference these names, never raw hex values.
 */

export interface ColorTokens {
  background: string;
  surface: string;
  surfaceRaised: string;
  surfaceSunken: string;
  border: string;
  borderStrong: string;
  textPrimary: string;
  textSecondary: string;
  textInverse: string;
  primary: string;
  primaryPressed: string;
  onPrimary: string;
  primarySubtle: string;
  onPrimarySubtle: string;
  positive: string;
  positivePressed: string;
  onPositive: string;
  positiveSubtle: string;
  onPositiveSubtle: string;
  caution: string;
  cautionSubtle: string;
  onCautionSubtle: string;
  danger: string;
  dangerPressed: string;
  onDanger: string;
  dangerSubtle: string;
  onDangerSubtle: string;
  focusRing: string;
  skeleton: string;
  disabledSurface: string;
  disabledText: string;
  scrim: string;
}

export const lightColors: ColorTokens = {
  background: '#F7F6F2',
  surface: '#FFFFFF',
  surfaceRaised: '#FFFFFF',
  surfaceSunken: '#EFEDE7',
  border: '#D9D6CE',
  borderStrong: '#8C877C',
  textPrimary: '#1A1C20',
  textSecondary: '#4A4F57',
  textInverse: '#FFFFFF',
  primary: '#1B4A8F',
  primaryPressed: '#143A72',
  onPrimary: '#FFFFFF',
  primarySubtle: '#E3ECF8',
  onPrimarySubtle: '#143A72',
  positive: '#1E6B43',
  positivePressed: '#175536',
  onPositive: '#FFFFFF',
  positiveSubtle: '#E2F1E8',
  onPositiveSubtle: '#175536',
  caution: '#8A5300',
  cautionSubtle: '#FBEFD9',
  onCautionSubtle: '#6B4000',
  danger: '#B3261E',
  dangerPressed: '#8C1D17',
  onDanger: '#FFFFFF',
  dangerSubtle: '#FBE4E2',
  onDangerSubtle: '#8C1D17',
  focusRing: '#1B4A8F',
  skeleton: '#E6E3DC',
  disabledSurface: '#E6E3DC',
  disabledText: '#5C5850',
  scrim: 'rgba(16, 18, 22, 0.45)',
};

export const darkColors: ColorTokens = {
  background: '#121417',
  surface: '#1B1E23',
  surfaceRaised: '#23272D',
  surfaceSunken: '#0E1012',
  border: '#343941',
  borderStrong: '#7C838E',
  textPrimary: '#ECEEF1',
  textSecondary: '#B5BBC4',
  textInverse: '#121417',
  primary: '#8DB4F0',
  primaryPressed: '#A9C7F5',
  onPrimary: '#0D2347',
  primarySubtle: '#1E2E49',
  onPrimarySubtle: '#C9DBF8',
  positive: '#7FCFA0',
  positivePressed: '#9ADBB4',
  onPositive: '#0B2A19',
  positiveSubtle: '#163222',
  onPositiveSubtle: '#B8E6CA',
  caution: '#F0B860',
  cautionSubtle: '#3A2B12',
  onCautionSubtle: '#F6D49B',
  danger: '#F2958E',
  dangerPressed: '#F6B1AC',
  onDanger: '#3D0D0A',
  dangerSubtle: '#3D1B19',
  onDangerSubtle: '#F8C5C1',
  focusRing: '#8DB4F0',
  skeleton: '#2A2F36',
  disabledSurface: '#2A2F36',
  disabledText: '#9AA1AB',
  scrim: 'rgba(0, 0, 0, 0.6)',
};

/** 8 dp rhythm. */
export const spacing = {
  xxs: 2,
  xs: 4,
  sm: 8,
  md: 16,
  lg: 24,
  xl: 32,
  xxl: 48,
} as const;

export const radius = {
  sm: 6,
  md: 10,
  lg: 16,
  pill: 999,
} as const;

/** Minimum touch targets: 44 pt on iOS, 48 dp on Android. */
export const touchTarget = {
  ios: 44,
  android: 48,
} as const;

/** Meaningful micro-interactions between 150 and 300 ms. */
export const motion = {
  fast: 150,
  standard: 220,
  slow: 300,
  skeletonDelay: 300,
} as const;

/** System fonts only; sizes scale with Dynamic Type / font scale. */
export const typography = {
  display: { fontSize: 28, lineHeight: 34, fontWeight: '700' },
  title: { fontSize: 20, lineHeight: 26, fontWeight: '600' },
  headline: { fontSize: 17, lineHeight: 22, fontWeight: '600' },
  body: { fontSize: 16, lineHeight: 22, fontWeight: '400' },
  callout: { fontSize: 15, lineHeight: 20, fontWeight: '400' },
  caption: { fontSize: 13, lineHeight: 18, fontWeight: '400' },
  label: { fontSize: 14, lineHeight: 18, fontWeight: '600' },
} as const;

export type ThemeName = 'light' | 'dark';

export function colorsFor(theme: ThemeName): ColorTokens {
  return theme === 'dark' ? darkColors : lightColors;
}

function channel(value: number): number {
  const c = value / 255;
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

export function relativeLuminance(hex: string): number {
  const clean = hex.replace('#', '');
  const r = parseInt(clean.slice(0, 2), 16);
  const g = parseInt(clean.slice(2, 4), 16);
  const b = parseInt(clean.slice(4, 6), 16);
  return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b);
}

export function contrastRatio(foreground: string, background: string): number {
  const a = relativeLuminance(foreground);
  const b = relativeLuminance(background);
  const [hi, lo] = a > b ? [a, b] : [b, a];
  return (hi + 0.05) / (lo + 0.05);
}

/** Text/background pairs that must meet 4.5:1. */
export const textPairs: ReadonlyArray<[keyof ColorTokens, keyof ColorTokens]> = [
  ['textPrimary', 'background'],
  ['textPrimary', 'surface'],
  ['textSecondary', 'background'],
  ['textSecondary', 'surface'],
  ['textPrimary', 'surfaceSunken'],
  ['textSecondary', 'surfaceSunken'],
  ['onPrimary', 'primary'],
  ['onPrimary', 'primaryPressed'],
  ['onPositive', 'positive'],
  ['onDanger', 'danger'],
  ['onPrimarySubtle', 'primarySubtle'],
  ['onPositiveSubtle', 'positiveSubtle'],
  ['onCautionSubtle', 'cautionSubtle'],
  ['onDangerSubtle', 'dangerSubtle'],
  ['primary', 'surface'],
  ['primary', 'background'],
  ['danger', 'surface'],
  ['positive', 'surface'],
  ['caution', 'surface'],
  ['disabledText', 'disabledSurface'],
];
