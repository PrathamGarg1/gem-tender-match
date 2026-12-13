import { useCallback, useEffect, useRef, useState } from 'react';
import {
  ApiClientError,
  type Api,
  type CatalogRun,
  type CatalogRunList,
} from '@onbusiness/api-client';

const ACTIVE_POLL_MS = 3000;

const PHASES: Record<string, string> = {
  walk: 'Reading GeM list pages',
  walk_retrying: 'Waiting to retry GeM',
  embed: 'Embedding new and changed tenders',
  build_index: 'Building the search index',
  commit: 'Publishing the new catalog',
  done: 'Done',
};

const STATUS: Record<CatalogRun['status'], string> = {
  running: 'Running',
  cancelling: 'Stopping safely',
  cancelled: 'Cancelled',
  interrupted: 'Interrupted',
  failed: 'Failed',
  succeeded: 'Succeeded',
};

export function formatIst(value: string | null | undefined): string {
  if (!value) return 'Never';
  const text = new Date(value).toLocaleString('en-IN', {
    timeZone: 'Asia/Kolkata',
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
  });
  return `${text} IST`;
}

function isActive(run: CatalogRun | null | undefined): boolean {
  return run?.status === 'running' || run?.status === 'cancelling';
}

function message(e: unknown): string {
  if (e instanceof ApiClientError) {
    if (e.code === 'catalog_run_active') return 'Another catalog run is already active.';
    if (e.code === 'not_resumable') return 'This run can no longer be resumed. Start a new run.';
    if (e.status === 0) return 'The server could not be reached. Try again.';
    return e.message;
  }
  return 'Something went wrong. Try again.';
}

type Action = 'refresh' | 'rebuild';

export function Catalog({ api }: { api: Api }) {
  const [data, setData] = useState<CatalogRunList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [rebuildStep, setRebuildStep] = useState<0 | 1 | 2>(0);
  const [rebuildText, setRebuildText] = useState('');
  const [confirmCancel, setConfirmCancel] = useState(false);
  // One key per intended start, reused when a retryable failure leaves the outcome unknown.
  const keys = useRef<Partial<Record<Action, string>>>({});

  const load = useCallback(async () => {
    try {
      setData(await api.catalogRuns());
    } catch (e) {
      setError(message(e));
    }
  }, [api]);

  useEffect(() => {
    void load();
  }, [load]);

  const current = data?.status.current_run ?? null;
  const active = isActive(current);

  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => void load(), ACTIVE_POLL_MS);
    return () => clearInterval(timer);
  }, [active, load]);

  const start = async (action: Action) => {
    setBusy(true);
    setError(null);
    keys.current[action] ??= crypto.randomUUID();
    const key = keys.current[action];
    try {
      if (action === 'refresh') await api.startRefresh(key);
      else await api.startRebuild(key);
      delete keys.current[action];
      setRebuildStep(0);
      setRebuildText('');
    } catch (e) {
      if (!(e instanceof ApiClientError && e.retryable)) delete keys.current[action];
      setError(message(e));
    } finally {
      setBusy(false);
      await load();
    }
  };

  const runAction = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
      setConfirmCancel(false);
      await load();
    }
  };

  if (!data) {
    return error ? <p role="alert">{error}</p> : <p role="status">Loading catalog...</p>;
  }

  const status = data.status;
  const resumable = data.runs.filter((r) => r.resumable && !isActive(r));
  const shown = current ?? data.runs[0] ?? null;

  return (
    <>
      {error ? (
        <p role="alert" className="error">
          {error}
        </p>
      ) : null}

      <section className="card" aria-labelledby="catalog-title">
        <h2 id="catalog-title">Catalog</h2>
        {status.stale ? (
          <p role="alert" className="warning" data-testid="stale">
            No refresh has completed in the last 24 hours. Search results may include closed or
            missing tenders.
          </p>
        ) : null}
        <dl className="facts">
          <dt>Last successful refresh</dt>
          <dd data-testid="last-refresh">{formatIst(status.last_successful_refresh_at)}</dd>
          <dt>Open tenders</dt>
          <dd data-testid="open-tenders">{status.open_tenders.toLocaleString('en-IN')}</dd>
          <dt>Index version</dt>
          <dd data-testid="index-version">
            {status.index_version ?? 'No index yet'} (catalog {status.catalog_version})
          </dd>
        </dl>
        <div className="actions">
          <button type="button" disabled={busy || active} onClick={() => void start('refresh')}>
            Refresh GeM and update index
          </button>
          <button
            type="button"
            className="danger"
            disabled={busy || active || rebuildStep !== 0}
            onClick={() => setRebuildStep(1)}
          >
            Full index rebuild
          </button>
        </div>
        {active ? (
          <p className="hint">A run is in progress. New runs can start when it finishes.</p>
        ) : null}

        {rebuildStep === 1 ? (
          <div className="confirm" role="group" aria-labelledby="rebuild-title">
            <h3 id="rebuild-title">Full index rebuild</h3>
            <p>
              A rebuild reads every open tender from GeM again and re-embeds all of them. It takes
              much longer than a refresh. Search keeps serving the current index until it finishes.
            </p>
            <label htmlFor="rebuild-confirm">Type REBUILD to continue</label>
            <input
              id="rebuild-confirm"
              autoComplete="off"
              value={rebuildText}
              onChange={(e) => setRebuildText(e.target.value)}
            />
            <div className="actions">
              <button
                type="button"
                className="danger"
                disabled={rebuildText !== 'REBUILD'}
                onClick={() => setRebuildStep(2)}
              >
                Continue
              </button>
              <button
                type="button"
                className="ghost"
                onClick={() => {
                  setRebuildStep(0);
                  setRebuildText('');
                }}
              >
                Cancel
              </button>
            </div>
          </div>
        ) : null}
        {rebuildStep === 2 ? (
          <div className="confirm" role="alertdialog" aria-labelledby="rebuild-final">
            <h3 id="rebuild-final">Start the full rebuild now?</h3>
            <div className="actions">
              <button
                type="button"
                className="danger"
                disabled={busy}
                onClick={() => void start('rebuild')}
              >
                Start full rebuild
              </button>
              <button
                type="button"
                className="ghost"
                onClick={() => {
                  setRebuildStep(0);
                  setRebuildText('');
                }}
              >
                Go back
              </button>
            </div>
          </div>
        ) : null}
      </section>

      {shown ? (
        <section className="card" aria-labelledby="run-title">
          <h2 id="run-title">{current ? 'Current run' : 'Last run'}</h2>
          <RunFacts run={shown} />
          {current?.status === 'running' ? (
            confirmCancel ? (
              <div className="confirm" role="alertdialog" aria-labelledby="cancel-title">
                <p id="cancel-title">
                  Stop this run safely? It stops after the current step and can be resumed within 24
                  hours.
                </p>
                <div className="actions">
                  <button
                    type="button"
                    className="danger"
                    disabled={busy}
                    onClick={() => void runAction(() => api.cancelRun(current.run_id))}
                  >
                    Stop run
                  </button>
                  <button type="button" className="ghost" onClick={() => setConfirmCancel(false)}>
                    Keep running
                  </button>
                </div>
              </div>
            ) : (
              <button type="button" className="secondary" onClick={() => setConfirmCancel(true)}>
                Cancel run
              </button>
            )
          ) : null}
        </section>
      ) : null}

      {resumable.length > 0 ? (
        <section className="card" aria-labelledby="resume-title">
          <h2 id="resume-title">Resume an interrupted run</h2>
          <ul className="runs">
            {resumable.map((run) => (
              <li key={run.run_id}>
                <span>
                  {run.mode === 'rebuild' ? 'Rebuild' : 'Refresh'} started{' '}
                  {formatIst(run.started_at)}: {STATUS[run.status]}, page {run.page}
                  {run.total_pages ? ` of ${run.total_pages}` : ''}
                </span>
                <button
                  type="button"
                  disabled={busy || active}
                  onClick={() => void runAction(() => api.resumeRun(run.run_id))}
                  aria-label={`Resume ${run.mode} started ${formatIst(run.started_at)}`}
                >
                  Resume
                </button>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </>
  );
}

function RunFacts({ run }: { run: CatalogRun }) {
  return (
    <dl className="facts" data-testid="run-facts">
      <dt>Mode</dt>
      <dd>{run.mode === 'rebuild' ? 'Full rebuild' : 'Refresh'}</dd>
      <dt>Started</dt>
      <dd>{formatIst(run.started_at)}</dd>
      <dt>State</dt>
      <dd data-testid="run-state">
        {STATUS[run.status]}
        {isActive(run) ? `: ${PHASES[run.phase] ?? run.phase}` : ''}
        {run.error_code ? ` (${run.error_code})` : ''}
      </dd>
      <dt>GeM page</dt>
      <dd data-testid="run-page">
        {run.page}
        {run.total_pages ? ` of ${run.total_pages}` : ''}
      </dd>
      <dt>Rows seen</dt>
      <dd>{run.seen}</dd>
      <dt>New</dt>
      <dd>{run.new_count}</dd>
      <dt>Changed</dt>
      <dd>{run.changed_count}</dd>
      <dt>Closed</dt>
      <dd>{run.closed_count}</dd>
      <dt>Embedded</dt>
      <dd>{run.embedded_count}</dd>
      <dt>Errors</dt>
      <dd>{run.error_count}</dd>
    </dl>
  );
}
