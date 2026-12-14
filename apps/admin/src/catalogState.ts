import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ApiClientError,
  type Api,
  type CatalogRun,
  type CatalogRunList,
} from '@onbusiness/api-client';

const dateFormat = new Intl.DateTimeFormat('en-IN', {
  timeZone: 'Asia/Kolkata',
  day: 'numeric',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
});

export function formatIst(value: string | null | undefined): string {
  return value ? `${dateFormat.format(new Date(value))} IST` : 'Never';
}

export function isActive(run?: CatalogRun | null) {
  return run?.status === 'running' || run?.status === 'cancelling';
}

export function message(e: unknown): string {
  if (e instanceof ApiClientError) {
    if (e.code === 'catalog_run_active') return 'Another catalog run is already active.';
    if (e.code === 'not_resumable') return 'This run can no longer be resumed. Start a new run.';
    if (e.status === 0) return 'The server could not be reached. Try again.';
    return e.message;
  }
  return 'Something went wrong. Try again.';
}

type Action = 'refresh' | 'rebuild';
type Command = { action: Action } | { action: 'cancel' | 'resume'; id: string };

// randomUUID requires a secure context. Local testing over a LAN can use HTTP.
function requestKey() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const h = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
  return [h.slice(0, 8), h.slice(8, 12), h.slice(12, 16), h.slice(16, 20), h.slice(20)].join('-');
}

export function useCatalog(api: Api) {
  const [data, setData] = useState<CatalogRunList | null>(null);
  const [readError, setReadError] = useState('');
  const [writeError, setWriteError] = useState('');
  const [busy, setBusy] = useState<Command['action'] | null>(null);
  const [checking, setChecking] = useState(false);
  const keys = useRef<Partial<Record<Action, string>>>({});
  const sequence = useRef(0);
  const reading = useRef(false);
  const writing = useRef(false);

  const load = useCallback(async () => {
    if (writing.current || reading.current) return;
    const id = ++sequence.current;
    reading.current = true;
    setChecking(true);
    try {
      const result = await api.catalogRuns();
      if (id !== sequence.current) return;
      setData(result);
      setReadError('');
    } catch (e) {
      if (id === sequence.current) setReadError(message(e));
    } finally {
      if (id === sequence.current) {
        reading.current = false;
        setChecking(false);
      }
    }
  }, [api]);

  useEffect(() => {
    void load();
    return () => {
      sequence.current++;
      reading.current = false;
    };
  }, [load]);

  const active = isActive(data?.status.current_run);
  // Observe scheduled and manual runs without starting work from the browser.
  useEffect(() => {
    const check = () => {
      if (!document.hidden) void load();
    };
    const timer = window.setInterval(check, active ? 3000 : readError ? 10000 : 60000);
    document.addEventListener('visibilitychange', check);
    window.addEventListener('online', check);
    return () => {
      clearInterval(timer);
      document.removeEventListener('visibilitychange', check);
      window.removeEventListener('online', check);
    };
  }, [active, readError, load]);

  const execute = async (command: Command) => {
    if (writing.current) return;
    // An earlier poll must never overwrite a newer action and its follow-up read.
    sequence.current++;
    reading.current = false;
    writing.current = true;
    const { action } = command;
    setBusy(action);
    setChecking(false);
    setWriteError('');
    try {
      let run: CatalogRun;
      if ('id' in command) {
        run =
          action === 'cancel' ? await api.cancelRun(command.id) : await api.resumeRun(command.id);
      } else {
        const key = (keys.current[command.action] ??= requestKey());
        run = action === 'refresh' ? await api.startRefresh(key) : await api.startRebuild(key);
        delete keys.current[command.action];
      }
      // Keep controls and polling in sync even if the next /catalog-runs fetch fails.
      if (isActive(run)) {
        setData(
          (prev) =>
            prev && {
              status: { ...prev.status, current_run: run },
              runs: [run, ...prev.runs.filter((r) => r.run_id !== run.run_id)],
            },
        );
      }
    } catch (e) {
      if (!('id' in command) && !(e instanceof ApiClientError && e.retryable)) {
        delete keys.current[command.action];
      }
      setWriteError(message(e));
    } finally {
      writing.current = false;
      await load();
      setBusy(null);
    }
  };

  return {
    data,
    active,
    busy,
    checking,
    load,
    execute,
    readError,
    writeError,
    dismissError: () => setWriteError(''),
  };
}
