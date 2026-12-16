import { StrictMode } from 'react';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {
  ApiClientError,
  type Api,
  type CatalogRun,
  type CatalogRunList,
} from '@onbusiness/api-client';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { App, fetchConfig } from './App';
import { accessToken, authorizeUrl, codeChallenge } from './auth';
import { Catalog } from './Catalog';

const CONFIG = { authRequired: true, cognitoDomain: 'auth.example.test', clientId: 'admin-client' };
const loadConfig = () => Promise.resolve(CONFIG);

function run(overrides: Partial<CatalogRun> = {}): CatalogRun {
  return {
    run_id: 'run-1',
    mode: 'refresh',
    status: 'running',
    phase: 'walk',
    page: 12,
    total_pages: 40,
    num_found: 4000,
    seen: 1200,
    new_count: 30,
    changed_count: 5,
    closed_count: 2,
    embedded_count: 0,
    error_count: 1,
    error_code: null,
    started_at: '2026-12-13T04:30:00Z',
    finished_at: null,
    resumable: false,
    ...overrides,
  };
}

function runs(current: CatalogRun | null, extra: CatalogRun[] = [], stale = false): CatalogRunList {
  return {
    status: {
      last_successful_refresh_at: '2026-12-12T04:30:00Z',
      open_tenders: 41234,
      catalog_version: 7,
      index_version: 'bge-small-en-v1.5@aa8f8b0',
      stale,
      current_run: current,
    },
    runs: [...(current ? [current] : []), ...extra],
  };
}

function fakeApi(list: CatalogRunList) {
  return {
    catalogRuns: vi.fn(async () => list),
    startRefresh: vi.fn(async (_key: string) => run()),
    startRebuild: vi.fn(async (_key: string) => run({ mode: 'rebuild' })),
    cancelRun: vi.fn(async () => run({ status: 'cancelling' })),
    resumeRun: vi.fn(async () => run()),
  };
}

function asApi(api: ReturnType<typeof fakeApi>): Api {
  return api as unknown as Api;
}

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

beforeEach(() => {
  window.history.replaceState(null, '', '/admin/');
  vi.unstubAllGlobals();
});

describe('open catalog admin', () => {
  it('retries a dropped public read once and never retries an HTTP denial', async () => {
    const request = vi
      .fn()
      .mockRejectedValueOnce(new TypeError('Network request failed'))
      .mockResolvedValueOnce(json(200, CONFIG))
      .mockResolvedValueOnce(json(403, {}));
    vi.stubGlobal('fetch', request);
    await expect(fetchConfig()).resolves.toEqual(CONFIG);
    await expect(fetchConfig()).rejects.toThrow('Config unavailable');
    expect(request).toHaveBeenCalledTimes(3);
  });

  it('shows the catalog with no sign-in', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = input instanceof Request ? input.url : String(input);
        if (url === '/admin/config.json') return json(200, { authRequired: false });
        if (url.includes('/v1/admin/catalog-runs')) return json(200, runs(null));
        return json(404, {});
      }),
    );
    render(<App />);
    expect(
      await screen.findByRole('button', { name: 'Refresh GeM and update index' }),
    ).toBeEnabled();
    expect(screen.queryByRole('button', { name: 'Sign in' })).toBeNull();
  });
});

describe('Cognito PKCE sign-in', () => {
  it('builds an S256 authorization request and remembers only the verifier and state', async () => {
    const url = new URL(await authorizeUrl(CONFIG));
    expect(url.origin).toBe('https://auth.example.test');
    expect(url.pathname).toBe('/oauth2/authorize');
    const p = url.searchParams;
    expect(p.get('response_type')).toBe('code');
    expect(p.get('client_id')).toBe('admin-client');
    expect(p.get('redirect_uri')).toBe(`${window.location.origin}/admin/callback`);
    expect(p.get('code_challenge_method')).toBe('S256');
    const stored = JSON.parse(sessionStorage.getItem('onbusiness.admin.pkce') ?? '{}');
    expect(p.get('state')).toBe(stored.state);
    expect(p.get('code_challenge')).toBe(await codeChallenge(stored.verifier));
    expect(stored.verifier.length).toBeGreaterThanOrEqual(43);
  });

  it('rejects a callback whose state does not match, without calling Cognito', async () => {
    await authorizeUrl(CONFIG);
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    window.history.replaceState(null, '', '/admin/callback?code=abc&state=forged');
    render(
      <StrictMode>
        <App loadConfig={loadConfig} navigate={vi.fn()} />
      </StrictMode>,
    );
    expect(await screen.findByRole('alert')).toHaveTextContent(/sign-in link is not valid/);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(window.location.pathname).toBe('/admin/');
  });

  it('exchanges the code with the verifier and sends only the access token to the API', async () => {
    const authorize = new URL(await authorizeUrl(CONFIG));
    const { verifier } = JSON.parse(sessionStorage.getItem('onbusiness.admin.pkce') ?? '{}');
    const seen: { url: string; body?: string; auth?: string | null }[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        if (input instanceof Request) {
          seen.push({ url: input.url, auth: input.headers.get('Authorization') });
          if (input.url.endsWith('/v1/admin/me'))
            return json(200, { username: 'owner', groups: ['admins'] });
          return json(200, runs(null));
        }
        seen.push({ url: String(input), body: String(init?.body) });
        return json(200, {
          access_token: 'access-1',
          id_token: 'id-1',
          refresh_token: 'refresh-1',
          expires_in: 3600,
        });
      }),
    );
    window.history.replaceState(
      null,
      '',
      `/admin/callback?code=the-code&state=${authorize.searchParams.get('state')}`,
    );
    render(
      <StrictMode>
        <App loadConfig={loadConfig} navigate={vi.fn()} />
      </StrictMode>,
    );
    expect(await screen.findByText('owner')).toBeInTheDocument();
    expect(await screen.findByTestId('open-tenders')).toHaveTextContent('41,234');

    const token = new URLSearchParams(seen[0]!.body);
    expect(seen[0]!.url).toBe('https://auth.example.test/oauth2/token');
    expect(Object.fromEntries(token)).toEqual({
      client_id: 'admin-client',
      grant_type: 'authorization_code',
      code: 'the-code',
      redirect_uri: `${window.location.origin}/admin/callback`,
      code_verifier: verifier,
    });
    const apiCalls = seen.filter((s) => s.url.includes('/v1/admin/'));
    expect(apiCalls.length).toBeGreaterThanOrEqual(2);
    expect(apiCalls.every((s) => s.auth === 'Bearer access-1')).toBe(true);
    expect(window.location.pathname).toBe('/admin/');
    expect(window.location.search).toBe('');
  });

  it('shows a non-admin account no catalog controls', async () => {
    sessionStorage.setItem(
      'onbusiness.admin.tokens',
      JSON.stringify({ accessToken: 'a', refreshToken: null, expiresAt: Date.now() + 3600_000 }),
    );
    const fetchMock = vi.fn(async () =>
      json(403, {
        error: { code: 'forbidden', message: 'Admin group required.', retryable: false },
      }),
    );
    vi.stubGlobal('fetch', fetchMock);
    render(
      <StrictMode>
        <App loadConfig={loadConfig} navigate={vi.fn()} />
      </StrictMode>,
    );
    expect(await screen.findByText('Not an admin')).toBeInTheDocument();
    expect(screen.queryByText('Refresh GeM and update index')).toBeNull();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('refreshes an access token shortly before it expires', async () => {
    sessionStorage.setItem(
      'onbusiness.admin.tokens',
      JSON.stringify({ accessToken: 'old', refreshToken: 'r1', expiresAt: Date.now() + 10_000 }),
    );
    const fetchMock = vi.fn(async (_url: RequestInfo | URL, init?: RequestInit) => {
      expect(new URLSearchParams(String(init?.body)).get('grant_type')).toBe('refresh_token');
      return json(200, { access_token: 'new', expires_in: 3600 });
    });
    vi.stubGlobal('fetch', fetchMock);
    const [a, b] = await Promise.all([accessToken(CONFIG), accessToken(CONFIG)]);
    expect([a, b]).toEqual(['new', 'new']);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(JSON.parse(sessionStorage.getItem('onbusiness.admin.tokens') ?? '{}').refreshToken).toBe(
      'r1',
    );
  });

  it('signs out by revoking the refresh token and going to the hosted logout', async () => {
    sessionStorage.setItem(
      'onbusiness.admin.tokens',
      JSON.stringify({ accessToken: 'a', refreshToken: 'r1', expiresAt: Date.now() + 3600_000 }),
    );
    const calls: string[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        if (input instanceof Request) {
          return input.url.endsWith('/v1/admin/me')
            ? json(200, { username: 'owner', groups: ['admins'] })
            : json(200, runs(null));
        }
        calls.push(String(input));
        return new Response(null, { status: 200 });
      }),
    );
    const navigate = vi.fn();
    render(<App loadConfig={loadConfig} navigate={navigate} />);
    await userEvent.click(await screen.findByRole('button', { name: 'Sign out' }));
    await waitFor(() => expect(navigate).toHaveBeenCalled());
    expect(calls).toEqual(['https://auth.example.test/oauth2/revoke']);
    const logout = new URL(navigate.mock.calls[0]![0] as string);
    expect(logout.pathname).toBe('/logout');
    expect(logout.searchParams.get('logout_uri')).toBe(`${window.location.origin}/admin/`);
    expect(sessionStorage.getItem('onbusiness.admin.tokens')).toBeNull();
  });
});

describe('catalog screen', () => {
  it('separates the latest check from the last full refresh', async () => {
    const list = runs(null);
    list.status.last_incremental_at = '2026-12-12T06:30:00Z';
    render(<Catalog api={asApi(fakeApi(list))} />);
    expect(await screen.findByTestId('last-refresh')).toHaveTextContent('12:00 IST');
    expect(screen.getByText(/Full refresh ·/)).toHaveTextContent('10:00 IST');
  });

  it('shows freshness, the stale warning and blocks new runs while one is active', async () => {
    const api = fakeApi(runs(run(), [], true));
    render(<Catalog api={asApi(api)} />);
    expect(await screen.findByTestId('stale')).toHaveTextContent(/last 24 hours/);
    expect(screen.getByTestId('last-refresh')).toHaveTextContent('12 Dec 2026');
    expect(screen.getByTestId('last-refresh')).toHaveTextContent('10:00 IST');
    expect(screen.getByTestId('index-version')).toHaveTextContent('bge-small-en-v1.5@aa8f8b0');
    expect(screen.getByTestId('run-state')).toHaveTextContent('Running: Reading GeM list pages');
    expect(screen.getByTestId('run-page')).toHaveTextContent('12 of 40');
    expect(screen.getByRole('button', { name: 'Refresh GeM and update index' })).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Full index rebuild' })).toBeDisabled();
  });

  it('reuses the Idempotency-Key when a refresh outcome is unknown', async () => {
    const api = fakeApi(runs(null));
    api.startRefresh
      .mockRejectedValueOnce(new ApiClientError(0, { code: 'network_error', retryable: true }))
      .mockResolvedValueOnce(run());
    render(<Catalog api={asApi(api)} />);
    const button = await screen.findByRole('button', { name: 'Refresh GeM and update index' });
    await userEvent.click(button);
    expect(await screen.findByRole('alert')).toHaveTextContent(/could not be reached/);
    await userEvent.click(button);
    await waitFor(() => expect(api.startRefresh).toHaveBeenCalledTimes(2));
    const [first, second] = api.startRefresh.mock.calls.map((c) => c[0]);
    expect(first).toMatch(/^[0-9a-f-]{36}$/);
    expect(second).toBe(first);
    await userEvent.click(button);
    await waitFor(() => expect(api.startRefresh).toHaveBeenCalledTimes(3));
    expect(api.startRefresh.mock.calls[2]![0]).not.toBe(first);
  });

  it('starts a full rebuild only after typing REBUILD and a second confirmation', async () => {
    const api = fakeApi(runs(null));
    render(<Catalog api={asApi(api)} />);
    await userEvent.click(await screen.findByRole('button', { name: 'Full index rebuild' }));
    const proceed = screen.getByRole('button', { name: 'Continue' });
    expect(proceed).toBeDisabled();
    await userEvent.type(screen.getByLabelText('Type REBUILD to continue'), 'rebuild');
    expect(proceed).toBeDisabled();
    await userEvent.clear(screen.getByLabelText('Type REBUILD to continue'));
    await userEvent.type(screen.getByLabelText('Type REBUILD to continue'), 'REBUILD');
    await userEvent.click(proceed);
    expect(api.startRebuild).not.toHaveBeenCalled();
    expect(screen.getByText('Start the full rebuild now?')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Start full rebuild' }));
    await waitFor(() => expect(api.startRebuild).toHaveBeenCalledTimes(1));
    expect(api.startRefresh).not.toHaveBeenCalled();
  });

  it('shows the server conflict when another run is active', async () => {
    const api = fakeApi(runs(null));
    api.startRefresh.mockRejectedValueOnce(
      new ApiClientError(409, { code: 'catalog_run_active', message: 'x', retryable: false }),
    );
    render(<Catalog api={asApi(api)} />);
    await userEvent.click(
      await screen.findByRole('button', { name: 'Refresh GeM and update index' }),
    );
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Another catalog run is already active.',
    );
  });

  it('cancels the current run safely after confirmation', async () => {
    const api = fakeApi(runs(run()));
    render(<Catalog api={asApi(api)} />);
    await userEvent.click(await screen.findByRole('button', { name: 'Cancel run' }));
    expect(api.cancelRun).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: 'Stop run' }));
    await waitFor(() => expect(api.cancelRun).toHaveBeenCalledWith('run-1'));
  });

  it('shows how the last run ended once nothing is running, without a cancel control', async () => {
    const failed = run({ status: 'failed', phase: 'walk', error_code: 'gem_unavailable' });
    const api = fakeApi(runs(null, [failed]));
    render(<Catalog api={asApi(api)} />);
    expect(await screen.findByRole('heading', { name: 'Last run' })).toBeInTheDocument();
    expect(screen.getByTestId('run-state')).toHaveTextContent('Failed (gem_unavailable)');
    expect(screen.queryByRole('button', { name: 'Cancel run' })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Refresh GeM and update index' })).toBeEnabled();
  });

  it('explains how to recover when the index could not be saved', async () => {
    const failed = run({
      status: 'failed',
      phase: 'build_index',
      error_code: 'index_storage_full',
      resumable: true,
    });
    render(<Catalog api={asApi(fakeApi(runs(null, [failed])))} />);
    expect(await screen.findByTestId('run-state')).toHaveTextContent(
      'Free up space before resuming.',
    );
    expect(screen.getByRole('button', { name: /^Resume refresh started/ })).toBeEnabled();
  });

  it('resumes an interrupted run from its checkpoint', async () => {
    const interrupted = run({ run_id: 'run-0', status: 'interrupted', resumable: true, page: 18 });
    const api = fakeApi(runs(null, [interrupted]));
    render(<Catalog api={asApi(api)} />);
    expect(await screen.findByText(/Interrupted, page 18 of 40/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /^Resume refresh started/ }));
    await waitFor(() => expect(api.resumeRun).toHaveBeenCalledWith('run-0'));
  });
});

describe('dashboard synchronization', () => {
  it('fails closed if the server cannot specify an access mode', async () => {
    const mock = vi.fn(async () => json(200, {}));
    vi.stubGlobal('fetch', mock);
    render(<App />);
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'Could not load admin access settings',
    );
    expect(mock).toHaveBeenCalledTimes(1);
    expect(screen.queryByText('Refresh GeM and update index')).toBeNull();
  });

  it('returns to sign-in if a protected catalog request expires mid-session', async () => {
    sessionStorage.setItem(
      'onbusiness.admin.tokens',
      JSON.stringify({
        accessToken: 'access',
        refreshToken: null,
        expiresAt: Date.now() + 3600_000,
      }),
    );
    const mock = vi
      .fn()
      .mockResolvedValueOnce(json(200, { username: 'owner', groups: ['admins'] }))
      .mockResolvedValueOnce(json(401, { error: { code: 'expired', message: 'Expired' } }));
    vi.stubGlobal('fetch', mock);
    render(<App loadConfig={loadConfig} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Your session ended');
    expect(sessionStorage.getItem('onbusiness.admin.tokens')).toBeNull();
    expect(screen.queryByText('Full index rebuild')).toBeNull();
  });

  it('retrieves the current status after an initial outage', async () => {
    const list = runs(null);
    list.status.daily_refresh_hour_ist = 5;
    const api = fakeApi(list);
    api.catalogRuns.mockRejectedValueOnce(new ApiClientError(0, {}));
    render(<Catalog api={asApi(api)} />);
    await userEvent.click(await screen.findByRole('button', { name: 'Retry' }));
    expect(await screen.findByText(/scheduled for 05:00 IST/)).toBeInTheDocument();
    expect(screen.queryByRole('alert')).toBeNull();
    expect(api.startRefresh).not.toHaveBeenCalled();
  });

  it('ignores a delayed status response from before a new refresh', async () => {
    const api = fakeApi(runs(run()));
    let resolveOld!: (list: CatalogRunList) => void;
    api.catalogRuns.mockResolvedValueOnce(runs(null)).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          resolveOld = resolve;
        }),
    );
    render(<Catalog api={asApi(api)} />);
    const start = await screen.findByRole('button', { name: 'Refresh GeM and update index' });
    await userEvent.click(screen.getByRole('button', { name: 'Check catalog status' }));
    await userEvent.click(start);
    await screen.findByRole('heading', { name: 'Current run' });
    await act(async () => {
      resolveOld(runs(null));
    });
    expect(start).toBeDisabled();
    expect(screen.getByTestId('run-state')).toHaveTextContent('Running');
  });

  it('does not carry a stop confirmation over to another run', async () => {
    const api = fakeApi(runs(run()));
    render(<Catalog api={asApi(api)} />);
    await userEvent.click(await screen.findByRole('button', { name: 'Cancel run' }));
    expect(screen.getByRole('button', { name: 'Stop run' })).toBeInTheDocument();
    api.catalogRuns.mockResolvedValueOnce(runs(run({ run_id: 'replacement', page: 3 })));
    await act(async () => {
      window.dispatchEvent(new Event('online'));
    });
    expect(screen.queryByRole('button', { name: 'Stop run' })).toBeNull();
    expect(screen.getByTestId('run-page')).toHaveTextContent('3 of 40');
    expect(api.cancelRun).not.toHaveBeenCalled();
  });

  it('can preview seller search without an admin token or analysis job', async () => {
    sessionStorage.setItem(
      'onbusiness.admin.tokens',
      JSON.stringify({
        accessToken: 'access',
        refreshToken: null,
        expiresAt: Date.now() + 3600_000,
      }),
    );
    const publicCalls: Request[] = [];
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: Request) => {
        if (input.url.endsWith('/v1/admin/me'))
          return json(200, { username: 'owner', groups: ['admins'] });
        if (input.url.endsWith('/v1/admin/catalog-runs')) return json(200, runs(null));
        publicCalls.push(input);
        if (input.url.endsWith('/v1/search'))
          return json(200, {
            catalog_version: 7,
            candidates: [
              { bid_number: 'GEM/1', title: 'CCTV camera' },
              { bid_number: 'GEM/2', title: 'Closed item', end_at: '2020-01-01T10:00:00Z' },
            ],
          });
        return json(200, { catalog_version: 7, items: [], next_cursor: null });
      }),
    );
    render(<App loadConfig={loadConfig} />);
    await userEvent.click(await screen.findByRole('link', { name: 'Open tenders' }));
    await userEvent.type(await screen.findByRole('searchbox'), 'CCTV');
    await userEvent.click(screen.getByRole('button', { name: 'Search' }));
    expect(await screen.findByText('CCTV camera')).toBeInTheDocument();
    expect(screen.queryByText('Closed item')).not.toBeInTheDocument();
    expect(publicCalls.every((request) => !request.headers.has('Authorization'))).toBe(true);
    expect(await publicCalls.at(-1)!.json()).toEqual({
      query: 'CCTV',
      limit: 50,
      start_analysis: false,
    });
  });
});

it('lets visitors browse the catalog while reserving changes for signed-in admins', async () => {
  const calls: string[] = [];
  const navigate = vi.fn();
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const url = input instanceof Request ? input.url : String(input);
      calls.push(url);
      if (url === '/admin/overview.json') return json(200, runs(null));
      if (url.includes('/v1/tenders'))
        return json(200, { items: [], next_cursor: null, catalog_version: 7 });
      return json(404, {});
    }),
  );
  render(
    <App loadConfig={async () => ({ ...CONFIG, publicOverview: true })} navigate={navigate} />,
  );
  expect(await screen.findByTestId('open-tenders')).toHaveTextContent('41,234');
  expect(screen.queryByRole('button', { name: 'Full index rebuild' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Refresh GeM and update index' })).toBeNull();
  expect(screen.queryByRole('link', { name: 'Run history' })).toBeNull();
  expect(screen.getByRole('link', { name: 'Search tenders' })).toHaveAttribute('href', '/');
  expect(calls.every((url) => !url.includes('/v1/admin/'))).toBe(true);
  await userEvent.click(screen.getByRole('button', { name: 'Sign in to manage' }));
  await waitFor(() =>
    expect(navigate).toHaveBeenCalledWith(expect.stringContaining('https://auth.example.test/')),
  );
});
