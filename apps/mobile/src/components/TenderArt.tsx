import { Image, View } from 'react-native';
import { productColors } from '@onbusiness/design-tokens';
import { picks } from '../products';
import { useTheme } from '../theme';
import { AppText } from './ui';

// Keep thumbnails illustrative. Only use unambiguous whole words, never fuzzy eligibility matches.
const subjects: [RegExp, string][] = [
  [/\b(?:solar|photovoltaic)\b/, 'Solar lights'],
  [/\b(?:ro|reverse osmosis|water purifiers?)\b/, 'RO plants'],
  [/\bcctv\b/, 'CCTV'],
  [/\b(?:toner|cartridges?)\b/, 'Cartridges'],
  [/\b(?:notebooks?|laptops?)\b/, 'Laptops'],
  [/\b(?:desktop|workstation|pc)s?\b/, 'Desktops'],
  [/\b(?:air condition(?:ing|ers?)|split ac)\b/, 'Split ACs'],
  [/\b(?:led lights?|street ?lights?)\b/, 'LED lights'],
  [/\b(?:dg sets?|gensets?|generators?)\b/, 'Generators'],
  [/\b(?:security guards?|security services)\b/, 'Security staff'],
  [/\b(?:housekeeping|cleaning services)\b/, 'Cleaning'],
  [/\b(?:vehicle hiring|cab hiring|hiring of vehicles?)\b/, 'Cab hire'],
  [/\b(?:printers?|mfp)\b/, 'Printers'],
  [/\bchairs?\b/, 'Chairs'],
  [/\btractors?\b/, 'Tractors'],
  [/\bcameras?\b/, 'Cameras'],
  [/\bprojectors?\b/, 'Projectors'],
  [/\bservers?\b/, 'Servers'],
  [/\bbatter(?:y|ies)\b/, 'Batteries'],
  [/\bups\b/, 'UPS systems'],
  [/\bwater coolers?\b/, 'Water coolers'],
];
const products = new Map(picks.map((p) => [p.name.toLowerCase(), p]));
const art = {
  eligibility: [require('../../assets/supply/cert.webp'), productColors.mint],
  risks: [require('../../assets/supply/risk.webp'), productColors.melon],
  points: [require('../../assets/supply/lens.webp'), productColors.sun],
  items: [require('../../assets/supply/parcel.webp'), productColors.peach],
  delivery: [require('../../assets/supply/cart.webp'), productColors.sky],
  documents: [require('../../assets/supply/paper.webp'), productColors.lilac],
  limits: [require('../../assets/supply/safe.webp'), productColors.sun],
  place: [require('../../assets/supply/geo.webp'), productColors.mint],
} as const;
export type ArtKind = keyof typeof art;

export function TenderArt({
  title,
  kind = 'documents',
  size = 54,
}: {
  title?: string;
  kind?: ArtKind;
  size?: number;
}) {
  const name = title?.trim().toLowerCase() ?? '';
  const product =
    products.get(name) ??
    (name
      ? products.get(subjects.find(([re]) => re.test(name))?.[1].toLowerCase() ?? '')
      : undefined);
  const [image, color] = art[kind];
  return (
    <View
      accessible={false}
      importantForAccessibility="no-hide-descendants"
      accessibilityElementsHidden
      style={{
        width: size,
        height: size,
        alignItems: 'center',
        justifyContent: 'center',
        backgroundColor: product?.color ?? color,
        borderRadius: size * 0.29,
      }}
    >
      <Image
        accessible={false}
        source={product?.image ?? image}
        resizeMode="contain"
        style={{ width: '81%', height: '81%' }}
      />
    </View>
  );
}

export function IllustratedHeading({
  kind,
  title,
  subtitle,
}: {
  kind: ArtKind;
  title: string;
  subtitle?: string;
}) {
  return (
    <View style={{ flexDirection: 'row', alignItems: 'center', gap: 12 }}>
      <TenderArt kind={kind} size={48} />
      <View style={{ flex: 1, gap: 2 }}>
        <AppText
          variant="title"
          style={{ fontWeight: '700', letterSpacing: -0.6 }}
          accessibilityRole="header"
        >
          {title}
        </AppText>
        {subtitle ? (
          <AppText variant="caption" tone="secondary">
            {subtitle}
          </AppText>
        ) : null}
      </View>
    </View>
  );
}

export function CheckIllustration({ size = 84 }: { size?: number }) {
  const { colors } = useTheme();
  return (
    <View
      accessible={false}
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
      style={{ width: size, height: size, alignItems: 'center', justifyContent: 'center' }}
    >
      <View
        style={{
          width: '90%',
          height: '90%',
          borderRadius: size / 2,
          backgroundColor: colors.primarySubtle,
        }}
      />
      <Image
        accessible={false}
        source={require('../../assets/supply/paper.webp')}
        resizeMode="contain"
        style={{
          width: '72%',
          height: '60%',
          position: 'absolute',
          left: 0,
          bottom: '7%',
          transform: [{ rotate: '-10deg' }],
        }}
      />
      <Image
        accessible={false}
        source={require('../../assets/supply/lens.webp')}
        resizeMode="contain"
        style={{
          width: '82%',
          height: '82%',
          position: 'absolute',
          top: 0,
          right: 0,
          transform: [{ rotate: '10deg' }],
        }}
      />
    </View>
  );
}
