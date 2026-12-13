import { View } from 'react-native';
import { useRouter } from 'expo-router';
import { AppButton, Banner } from '../src/components/ui';
import { useTheme } from '../src/theme';

export default function NotFound() {
  const router = useRouter();
  const { spacing } = useTheme();
  return (
    <View style={{ padding: spacing.md, gap: spacing.md }}>
      <Banner
        tone="info"
        title="Page not found"
        message="This link does not point to anything in the app."
      />
      <AppButton label="Go to search" onPress={() => router.replace('/')} />
    </View>
  );
}
