import { useNetInfo } from '@react-native-community/netinfo';
import { Banner } from './ui';

export function OfflineBanner() {
  const net = useNetInfo();
  if (net.isConnected !== false) return null;
  return (
    <Banner
      testID="offline-banner"
      tone="caution"
      title="You are offline"
      message="Results already on screen stay available. We will retry when you reconnect."
    />
  );
}
