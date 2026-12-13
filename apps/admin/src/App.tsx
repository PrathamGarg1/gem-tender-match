import { useEffect, useMemo, useState } from 'react';
import { ApiClientError, createApi, type Api } from '@onbusiness/api-client';
import {
  accessToken,
  authorizeUrl,
  clearSession,
  completeSignIn,
  hasSession,
  signOut,
  type AdminConfig,
} from './auth';
import { Catalog } from './Catalog';

export interface AppProps {
  loadConfig?: () => Promise<AdminConfig>;
  navigate?: (url: string) => void;
}

type View =
  | { kind: 'loading' }
  | { kind: 'unconfigured' }
  | { kind: 'signed-out'; message?: string }
  | { kind: 'forbidden'; username?: string }
  | { kind: 'ready'; username: string };

export async function fetchConfig(): Promise<AdminConfig> {
  const response = await fetch('/admin/config.json', { cache: 'no-store' });
  if (!response.ok) throw new Error('config unavailable');
  return (await response.json()) as AdminConfig;
}

function goTo(url: string): void {
  window.location.assign(url);
}

export function App({ loadConfig = fetchConfig, navigate = goTo }: AppProps) {
  const [config, setConfig] = useState<AdminConfig | null>(null);
  const [view, setView] = useState<View>({ kind: 'loading' });

  const api: Api | null = useMemo(
    () =>
      config
        ? createApi({ baseUrl: window.location.origin, getAccessToken: () => accessToken(config) })
        : null,
    [config],
  );

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      let cfg: AdminConfig;
      try {
        cfg = await loadConfig();
      } catch {
        if (!cancelled) setView({ kind: 'unconfigured' });
        return;
      }
      if (!cfg.cognitoDomain || !cfg.clientId) {
        if (!cancelled) setView({ kind: 'unconfigured' });
        return;
      }
      if (window.location.pathname.replace(/\/$/, '') === '/admin/callback') {
        try {
          await completeSignIn(cfg, window.location.search);
        } catch (e) {
          if (!cancelled) {
            setConfig(cfg);
            setView({ kind: 'signed-out', message: (e as Error).message });
          }
          window.history.replaceState(null, '', '/admin/');
          return;
        }
        window.history.replaceState(null, '', '/admin/');
      }
      if (!cancelled) setConfig(cfg);
    })();
    return () => {
      cancelled = true;
    };
  }, [loadConfig]);

  useEffect(() => {
    if (!config || !api) return;
    if (!hasSession()) {
      setView((v) => (v.kind === 'signed-out' ? v : { kind: 'signed-out' }));
      return;
    }
    let cancelled = false;
    void api
      .adminMe()
      .then((me) => {
        if (!cancelled) setView({ kind: 'ready', username: me.username });
      })
      .catch((e: unknown) => {
        if (cancelled) return;
        if (e instanceof ApiClientError && e.status === 403) {
          setView({ kind: 'forbidden' });
        } else {
          clearSession();
          setView({ kind: 'signed-out', message: 'Your session ended. Please sign in again.' });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [api, config]);

  const startSignIn = async () => {
    if (config) navigate(await authorizeUrl(config));
  };
  const endSession = async () => {
    if (config) navigate(await signOut(config));
  };

  return (
    <div className="shell">
      <header className="topbar">
        <h1>OnBusiness catalog admin</h1>
        {view.kind === 'ready' || view.kind === 'forbidden' ? (
          <div className="who">
            {view.kind === 'ready' ? <span>{view.username}</span> : null}
            <button type="button" className="ghost" onClick={() => void endSession()}>
              Sign out
            </button>
          </div>
        ) : null}
      </header>
      <main>
        {view.kind === 'loading' ? <p role="status">Loading...</p> : null}
        {view.kind === 'unconfigured' ? (
          <p role="alert">
            Admin sign-in is not configured on this server. Set COGNITO_DOMAIN and
            COGNITO_APP_CLIENT_ID.
          </p>
        ) : null}
        {view.kind === 'signed-out' ? (
          <section className="card narrow">
            <h2>Sign in</h2>
            <p>This page is only for the OnBusiness owner. Sign in with your admin account.</p>
            {view.message ? <p role="alert">{view.message}</p> : null}
            <button type="button" onClick={() => void startSignIn()}>
              Sign in
            </button>
          </section>
        ) : null}
        {view.kind === 'forbidden' ? (
          <section className="card narrow">
            <h2>Not an admin</h2>
            <p role="alert">
              This account is signed in but is not in the admins group, so it cannot manage the
              catalog.
            </p>
          </section>
        ) : null}
        {view.kind === 'ready' && api ? <Catalog api={api} /> : null}
      </main>
    </div>
  );
}
