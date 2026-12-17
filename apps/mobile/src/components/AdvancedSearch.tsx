import { Image, Pressable, View } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import { productColors } from '@onbusiness/design-tokens';
import { Rise } from './Tour';
import { AppText } from './ui';

export function AdvancedSearch({
  onPress,
  disabled = false,
  single = false,
  testID = 'find-best',
}: {
  onPress: () => void;
  disabled?: boolean;
  single?: boolean;
  testID?: string;
}) {
  return (
    <Rise distance={10}>
      <Pressable
        accessibilityRole="button"
        testID={testID}
        accessibilityLabel="Advanced Search"
        accessibilityHint="Set your limits, then check tender PDFs for eligibility and rejection risks"
        disabled={disabled}
        accessibilityState={{ disabled: disabled }}
        onPress={onPress}
        style={({ pressed }) => ({
          backgroundColor: pressed ? productColors.actionGoldPressed : productColors.actionGold,
          flexDirection: 'row',
          alignItems: 'center',
          gap: 10,
          borderRadius: 22,
          paddingHorizontal: 14,
          paddingVertical: 12,
          opacity: disabled ? 0.55 : 1,
        })}
      >
        <Image
          accessible={false}
          source={require('../../assets/supply/lens.webp')}
          resizeMode="contain"
          style={{ width: 46, height: 50 }}
        />
        <View style={{ flex: 1, gap: 2 }}>
          <AppText
            style={{
              fontSize: 19,
              lineHeight: 23,
              fontWeight: '700',
              color: productColors.actionInk,
              letterSpacing: -0.55,
            }}
          >
            Advanced Search
          </AppText>
          <AppText variant="caption" style={{ color: productColors.actionInk }}>
            {single
              ? 'Check this PDF for eligibility, EMD and rejection risks.'
              : 'Check PDFs for eligibility, EMD and rejection risks.'}
          </AppText>
        </View>
        <Ionicons name="arrow-forward-circle" size={36} color={productColors.actionInk} />
      </Pressable>
    </Rise>
  );
}
