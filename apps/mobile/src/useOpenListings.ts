import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState } from 'react-native';
import { useFocusEffect } from 'expo-router';
import { openListings } from '@onbusiness/api-client';
import { useApi } from './api';
import { useOffline } from './useOffline';

/** Revalidate the visible list without starting a PDF job or resending a query on every tick. */
export function useOpenListings<T extends { end_at: string | null; is_open?: boolean }>(
  rows: readonly T[],
  version: number | null,
  busy: boolean,
  refresh: () => Promise<void>,
) {
  const api = useApi();
  const offline = useOffline();
  const connected = !offline;
  const latest = useRef({ rows, version, busy, refresh });
  useEffect(() => {
    latest.current = { rows, version, busy, refresh };
  }, [rows, version, busy, refresh]);

  const [, tick] = useState(0);
  const { items, nextClose } = openListings(rows);
  useFocusEffect(
    useCallback(() => {
      let focused = true;
      let active = AppState.currentState !== 'background' && AppState.currentState !== 'inactive';
      let checking = false;
      const check = async (resume = false) => {
        if (!active || !focused) return;
        tick((n) => n + 1);
        const before = latest.current;
        if (!connected || before.busy || checking) return;
        checking = true;
        try {
          // Only retry failed initial requests on an explicit return or reconnect.
          // A deadline can pass offline without changing the published version.
          if (before.version == null && !resume) return;
          if (resume && (before.version == null || openListings(before.rows).expired)) {
            await before.refresh();
            return;
          }
          const head = await api.feed({ limit: 1 });
          if (!focused || !active || latest.current !== before) return;
          if (head.catalog_version !== before.version) await before.refresh();
        } catch {
          // Keep the last good list on a failed background check. Pull-to-refresh is still available.
        } finally {
          checking = false;
        }
      };
      void check(true);
      const sub = AppState.addEventListener('change', (state) => {
        active = state === 'active';
        if (active) void check(true);
      });
      const poll = setInterval(() => void check(), 60000);
      return () => {
        focused = false;
        sub.remove();
        clearInterval(poll);
      };
    }, [api, connected]),
  );

  useFocusEffect(
    useCallback(() => {
      const delay = nextClose - Date.now();
      if (!Number.isFinite(delay) || delay > 2147483647) return;
      const timer = setTimeout(
        () => {
          // Remove closed items even if the refresh fails or the phone is offline.
          tick((n) => n + 1);
          if (connected && AppState.currentState === 'active' && !latest.current.busy)
            void latest.current.refresh();
        },
        Math.max(1, delay),
      );
      return () => clearTimeout(timer);
    }, [connected, nextClose]),
  );
  return { items, offline };
}
