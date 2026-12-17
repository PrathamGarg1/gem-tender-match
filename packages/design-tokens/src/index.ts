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
  brand: string;
  onBrand: string;
  onBrandMuted: string;
  brandTint: string;
}

export const lightColors: ColorTokens = {
  background: '#F3F6FB',
  surface: '#FFFFFF',
  surfaceRaised: '#FFFFFF',
  surfaceSunken: '#EAF0F8',
  border: '#D9E1EF',
  borderStrong: '#77869F',
  textPrimary: '#112443',
  textSecondary: '#4D6080',
  textInverse: '#FFFFFF',
  primary: '#1B55CC',
  primaryPressed: '#153C94',
  onPrimary: '#FFFFFF',
  primarySubtle: '#E7EFFF',
  onPrimarySubtle: '#153C94',
  positive: '#067260',
  positivePressed: '#07594E',
  onPositive: '#FFFFFF',
  positiveSubtle: '#DCF5ED',
  onPositiveSubtle: '#07594E',
  caution: '#8A5300',
  cautionSubtle: '#FBEFD9',
  onCautionSubtle: '#6B4000',
  danger: '#B3261E',
  dangerPressed: '#8C1D17',
  onDanger: '#FFFFFF',
  dangerSubtle: '#FBE4E2',
  onDangerSubtle: '#8C1D17',
  focusRing: '#1B55CC',
  skeleton: '#E1E8F2',
  disabledSurface: '#E1E8F2',
  disabledText: '#495B77',
  scrim: 'rgba(16, 18, 22, 0.45)',
  brand: '#102A50',
  onBrand: '#FFFFFF',
  onBrandMuted: '#C0D5F6',
  brandTint: '#22416A',
};

export const darkColors: ColorTokens = {
  background: '#0A1324',
  surface: '#121F35',
  surfaceRaised: '#1A2A45',
  surfaceSunken: '#080F1C',
  border: '#2D405D',
  borderStrong: '#7C838E',
  textPrimary: '#ECEEF1',
  textSecondary: '#B5BBC4',
  textInverse: '#0A1324',
  primary: '#8DB4F0',
  primaryPressed: '#A9C7F5',
  onPrimary: '#0D2347',
  primarySubtle: '#1E2E49',
  onPrimarySubtle: '#C9DBF8',
  positive: '#6CE1C8',
  positivePressed: '#9AF1DE',
  onPositive: '#052F29',
  positiveSubtle: '#113831',
  onPositiveSubtle: '#B1F4E6',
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
  brand: '#102444',
  onBrand: '#F2F7FF',
  onBrandMuted: '#BDD0EE',
  brandTint: '#203B64',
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
  ['onBrand', 'brand'],
  ['onBrandMuted', 'brand'],
  ['onBrand', 'brandTint'],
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

// Seller app palette and illustration backgrounds.
export const sellerLight: ColorTokens = {
  ...colorsFor('light'),
  background: '#FFFEFA',
  textPrimary: '#141713',
  textSecondary: '#515B53',
  primary: '#0D7541',
  primaryPressed: '#095631',
  primarySubtle: '#E2F5E7',
  onPrimarySubtle: '#07502D',
  brand: '#10382C',
  brandTint: '#265640',
  onBrandMuted: '#D4EADC',
  border: '#E1E7DF',
  focusRing: '#117341',
};
export const sellerDark: ColorTokens = {
  ...colorsFor('dark'),
  background: '#121814',
  surface: '#1D251F',
  surfaceSunken: '#0D140F',
  surfaceRaised: '#222D25',
  primary: '#88E4AC',
  primaryPressed: '#AFF4C7',
  onPrimary: '#112C1B',
  primarySubtle: '#1E432D',
  onPrimarySubtle: '#D2FADB',
  brand: '#0D291D',
  brandTint: '#1A4734',
  onBrandMuted: '#CEE9DA',
  border: '#37433D',
};
export const productColors = {
  ink: '#10120F',
  inkPressed: '#30342F',
  paper: '#FFFEFA',
  groupText: '#52564F',
  shadow: 'rgba(0,10,4,0.45)',
  actionGold: '#FFCA44',
  actionGoldPressed: '#F5B92A',
  actionInk: '#163221',
  mint: '#daefd6',
  peach: '#ffdebf',
  sky: '#d6e5f8',
  sun: '#fae6a4',
  lilac: '#e9dcfa',
  melon: '#ffd5cc',
  custom: '#daf1e1',
  selected: '#0B8248',
  customInk: '#166943',
  certificate: '#FFE6A8',
  startup: '#D6EFDB',
} as const;
