import { Banner } from './ui';

export function OfflineBanner() {
  return (
    <Banner
      testID="offline-banner"
      tone="caution"
      title="You are offline"
      message="You can still view loaded results. Retry after reconnecting."
    />
  );
}
