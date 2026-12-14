import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {
  ApiClientError,
  type Api,
  type CatalogRun,
  type CatalogRunList,
} from '@onbusiness/api-client';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from './App';
import { Catalog } from './Catalog';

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
  it('shows the catalog with no sign-in', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async (input: RequestInfo | URL) => {
        const url = input instanceof Request ? input.url : String(input);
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

describe('catalog screen', () => {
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

  it('resumes an interrupted run from its checkpoint', async () => {
    const interrupted = run({ run_id: 'run-0', status: 'interrupted', resumable: true, page: 18 });
    const api = fakeApi(runs(null, [interrupted]));
    render(<Catalog api={asApi(api)} />);
    expect(await screen.findByText(/Interrupted, page 18 of 40/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /^Resume refresh started/ }));
    await waitFor(() => expect(api.resumeRun).toHaveBeenCalledWith('run-0'));
  });
});
