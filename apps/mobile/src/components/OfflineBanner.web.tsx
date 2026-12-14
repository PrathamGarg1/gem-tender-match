import { useEffect, useState } from 'react';
import { Banner } from './ui';

// Use browser connectivity events. The native reachability probe would make
// repeated requests outside the local preview and misreport offline status.
export function OfflineBanner() {
  const [offline, setOffline] = useState(false);
  useEffect(() => {
    const update = () => setOffline(!navigator.onLine);
    update();
    window.addEventListener('offline', update);
    window.addEventListener('online', update);
    return () => {
      window.removeEventListener('offline', update);
      window.removeEventListener('online', update);
    };
  }, []);
  if (!offline) return null;
  return (
    <Banner
      testID="offline-banner"
      tone="caution"
      title="You are offline"
      message="You can still view loaded results. Retry after reconnecting."
    />
  );
}
