import { useEffect, useMemo, useState } from 'react';
import { createApi, ApiClientError, type Api } from '@onbusiness/api-client';
import {
  accessToken,
  authorizeUrl,
  clearSession,
  completeSignIn,
  hasSession,
  signOut,
  type AdminConfig,
} from './auth';
import { Brand, Catalog } from './Catalog';

export interface AppProps {
  loadConfig?: () => Promise<AdminConfig>;
  navigate?: (url: string) => void;
}

type View =
  | { kind: 'loading' }
  | { kind: 'unavailable' }
  | { kind: 'signed-out'; config: AdminConfig; message?: string }
  | { kind: 'forbidden'; config: AdminConfig }
  | {
      kind: 'ready';
      api: Api;
      guest?: AdminConfig;
      account?: { username: string; config: AdminConfig };
    };

async function readPublic(url: '/admin/config.json' | '/admin/overview.json') {
  const signal = AbortSignal.timeout(15000);
  const get = () => fetch(url, { cache: 'no-store', signal });
  try {
    return await get();
  } catch (error) {
    if (!(error instanceof TypeError) || signal.aborted) throw error;
    await new Promise((resolve) => setTimeout(resolve, 400));
    if (signal.aborted) throw error;
    return get();
  }
}

export async function fetchConfig(): Promise<AdminConfig> {
  const response = await readPublic('/admin/config.json');
  if (!response.ok) throw new Error('Config unavailable');
  return response.json();
}

function goTo(url: string): void {
  window.location.assign(url);
}

export function App({ loadConfig = fetchConfig, navigate = goTo }: AppProps) {
  const [view, setView] = useState<View>({ kind: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const [redirecting, setRedirecting] = useState(false);
  const publicApi = useMemo(() => createApi({ baseUrl: window.location.origin }), []);

  useEffect(() => {
    let closed = false;
    async function boot() {
      const config = await loadConfig();
      if (closed) return;
      // Only the local server explicitly opts out. Missing settings must not open the dashboard.
      if (config.authRequired === false) {
        setView({ kind: 'ready', api: publicApi });
        return;
      }
      if (config.authRequired !== true || !config.cognitoDomain || !config.clientId) {
        setView({ kind: 'unavailable' });
        return;
      }
      if (window.location.pathname.replace(/\/$/, '') === '/admin/callback') {
        const search = window.location.search;
        window.history.replaceState(null, '', '/admin/');
        try {
          await completeSignIn(config, search);
        } catch (e) {
          clearSession();
          if (!closed) setView({ kind: 'signed-out', config, message: (e as Error).message });
          return;
        }
      }
      if (closed) return;
      if (!hasSession()) {
        if (config.publicOverview === true) {
          setView({
            kind: 'ready',
            guest: config,
            api: {
              ...publicApi,
              async catalogRuns() {
                const response = await readPublic('/admin/overview.json');
                if (!response.ok) throw new Error('Catalog unavailable');
                return response.json();
              },
            },
          });
          return;
        }
        setView({ kind: 'signed-out', config });
        return;
      }
      const api = createApi({
        baseUrl: window.location.origin,
        getAccessToken: () => accessToken(config),
        fetch: async (input, init) => {
          const response = await fetch(input, init);
          if (!closed && response.status === 401) {
            clearSession();
            setView({
              kind: 'signed-out',
              config,
              message: 'Your session ended. Please sign in again.',
            });
          }
          if (!closed && response.status === 403) setView({ kind: 'forbidden', config });
          return response;
        },
      });
      try {
        const { username } = await api.adminMe();
        if (!closed) setView({ kind: 'ready', api, account: { username, config } });
      } catch (e) {
        if (!(e instanceof ApiClientError && [401, 403].includes(e.status))) throw e;
      }
    }
    void boot().catch(() => {
      if (!closed) setView({ kind: 'unavailable' });
    });
    return () => {
      closed = true;
    };
  }, [loadConfig, publicApi, attempt]);

  const redirect = async (config: AdminConfig, login: boolean) => {
    setRedirecting(true);
    try {
      navigate(await (login ? authorizeUrl(config) : signOut(config)));
    } catch {
      setRedirecting(false);
      setView({
        kind: 'signed-out',
        config,
        message: 'Unable to open the sign-in service. Try again.',
      });
    }
  };

  if (view.kind === 'ready' && !redirecting) {
    const { account, guest } = view;
    return (
      <Catalog
        api={view.api}
        publicApi={publicApi}
        signIn={guest ? () => void redirect(guest, true) : undefined}
        account={
          account && {
            username: account.username,
            logout: () => void redirect(account.config, false),
          }
        }
      />
    );
  }

  return (
    <main className="auth">
      <section className="panel">
        <Brand />
        <h1>Tender catalog</h1>
        {view.kind === 'loading' || redirecting ? (
          <p role="status">Connecting…</p>
        ) : view.kind === 'unavailable' ? (
          <>
            <p role="alert">
              Could not load admin access settings. Check the server configuration and connection.
            </p>
            <button
              onClick={() => {
                setView({ kind: 'loading' });
                setAttempt((n) => n + 1);
              }}
            >
              Retry
            </button>
          </>
        ) : view.kind === 'signed-out' ? (
          <>
            <p>Sign in with your OnBusiness admin account to manage the GeM catalog.</p>
            {view.message && (
              <p role="alert" className="banner error">
                {view.message}
              </p>
            )}
            <button onClick={() => void redirect(view.config, true)}>Sign in</button>
          </>
        ) : (
          view.kind === 'forbidden' && (
            <>
              <h2>Not an admin</h2>
              <p role="alert">
                This account cannot manage the catalog. Sign out to try another account.
              </p>
              <button onClick={() => void redirect(view.config, false)}>Sign out</button>
            </>
          )
        )}
      </section>
    </main>
  );
}
