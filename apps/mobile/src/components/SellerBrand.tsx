import { Image, View } from 'react-native';

// The parakeet and wordmark should stay recognisable on launch, setup and return visits.
export function SellerBrand({ compact = false }: { compact?: boolean }) {
  const size = compact ? 29 : 36;
  return (
    <View
      testID="seller-brand"
      accessible
      accessibilityRole="image"
      accessibilityLabel="OnBusiness"
      style={{ flexDirection: 'row', flexShrink: 1, alignItems: 'center', gap: 8 }}
    >
      <Image
        source={require('../../assets/supply/brand.png')}
        resizeMode="contain"
        style={{ width: compact ? 128 : 166, height: size, flexShrink: 1, borderRadius: size / 2 }}
        accessible={false}
      />
    </View>
  );
}
