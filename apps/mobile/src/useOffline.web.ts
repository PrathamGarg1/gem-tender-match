import { useEffect, useState } from 'react';

// Use browser connectivity events. The native reachability probe would make
// repeated requests outside the local preview and misreport offline status.
export function useOffline() {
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
  return offline;
}
