import { useState } from 'react';
import type { CatalogRun } from '@onbusiness/api-client';
import { Icon } from './Icon';
import { formatIst, isActive } from './catalogState';

const STATUS: Record<CatalogRun['status'], string> = {
  running: 'Running',
  cancelling: 'Stopping safely',
  cancelled: 'Cancelled',
  interrupted: 'Interrupted',
  failed: 'Failed',
  succeeded: 'Succeeded',
};

const PHASES: Record<string, string> = {
  walk: 'Reading GeM list pages',
  walk_retrying: 'Waiting to retry GeM',
  embed: 'Indexing tender titles and categories',
  build_index: 'Building the search index',
  commit: 'Publishing the new catalog',
  done: 'Done',
};

const STEPS = ['Read GeM', 'Prepare search', 'Build index', 'Publish'];
const INDEX_ERRORS: Record<string, string> = {
  index_storage_full: 'Index storage is full. Free up space before resuming.',
  index_write_failed: 'Could not save the index. Check storage access before resuming.',
  internal_error: 'The index could not be built. Review the server logs before resuming.',
};
const STAGE: Record<string, number> = {
  walk: 0,
  walk_retrying: 0,
  embed: 1,
  build_index: 2,
  commit: 3,
  done: 4,
};

function mode(run: CatalogRun) {
  return run.mode === 'rebuild' ? 'Full rebuild' : 'Refresh';
}

function pages(run: CatalogRun) {
  return run.total_pages && run.page <= run.total_pages
    ? `${run.page} of ${run.total_pages}`
    : run.page;
}

function State({ run }: { run: CatalogRun }) {
  return <span className={`badge ${run.status}`}>{STATUS[run.status]}</span>;
}

function RunFacts({ run }: { run: CatalogRun }) {
  // The backend counts new, changed and closed rows at publication only.
  const published = run.status === 'succeeded';
  const stage = STAGE[run.phase] ?? 0;
  const stats = [
    ['Rows read', run.seen],
    ['Embedded', run.embedded_count],
    ['Errors', run.error_count],
    ['New', published ? run.new_count : null],
    ['Changed', published ? run.changed_count : null],
    ['Closed', published ? run.closed_count : null],
  ] as const;
  return (
    <div data-testid="run-facts">
      <div className="runline">
        <span data-testid="run-state" role="status">
          <State run={run} />
          {isActive(run) ? `: ${PHASES[run.phase] ?? run.phase}` : ''}
          {run.error_code
            ? run.phase === 'build_index' && Object.hasOwn(INDEX_ERRORS, run.error_code)
              ? ' · ' + INDEX_ERRORS[run.error_code]
              : ` (${run.error_code})`
            : ''}
        </span>
        <span>
          GeM page <strong data-testid="run-page">{pages(run)}</strong>
        </span>
      </div>
      <ol className="steps" aria-label="Run stages">
        {STEPS.map((step, index) => {
          const done = published || index < stage;
          const current = !done && index === stage;
          return (
            <li
              key={step}
              className={done ? 'done' : current ? run.status : ''}
              aria-current={current ? 'step' : undefined}
            >
              <span>
                {done ? (
                  <>
                    <Icon name="check" size={16} />
                    <span className="sr-only">Completed</span>
                  </>
                ) : (
                  index + 1
                )}
              </span>
              {step}
            </li>
          );
        })}
      </ol>
      <dl className="stats">
        {stats.map(([label, n]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd className={label === 'Errors' && n ? 'has-errors' : undefined}>
              {n === null ? (
                <>
                  <span aria-hidden="true">—</span>
                  <span className="sr-only">Unavailable before publication</span>
                </>
              ) : (
                n.toLocaleString('en-IN')
              )}
            </dd>
          </div>
        ))}
      </dl>
      <div className="run-footer">
        <span>
          {mode(run)} started {formatIst(run.started_at)}
        </span>
        {run.finished_at && <span>Ended {formatIst(run.finished_at)}</span>}
        {!published && <span>Changes appear only after publication.</span>}
      </div>
    </div>
  );
}

export function RunPanel({
  run,
  blocked,
  cancel,
  resume,
}: {
  run: CatalogRun;
  blocked: boolean;
  cancel: () => void;
  resume: () => void;
}) {
  return (
    <section className="panel" aria-labelledby="run-title">
      <div className="panel-heading">
        <h2 id="run-title">{isActive(run) ? 'Current run' : 'Last run'}</h2>
        {run.status === 'running' && (
          <button className="secondary" disabled={blocked} onClick={cancel}>
            Cancel run
          </button>
        )}
      </div>
      <RunFacts run={run} />
      {run.resumable && !isActive(run) && (
        <div className="resume">
          <div>
            <strong>Resume from the last checkpoint</strong>
            <p>
              {STATUS[run.status]}, page {pages(run)}. Starting a new run replaces this checkpoint.
            </p>
          </div>
          <button
            disabled={blocked}
            aria-label={`Resume ${run.mode} started ${formatIst(run.started_at)}`}
            onClick={resume}
          >
            Resume
          </button>
        </div>
      )}
    </section>
  );
}

export function RecentRuns({ runs }: { runs: CatalogRun[] }) {
  return (
    <section className="panel" aria-labelledby="recent-title">
      <div className="panel-heading">
        <h2 id="recent-title">Recent runs</h2>
        <a className="link" href="#history">
          View all <Icon name="arrow" size={16} />
        </a>
      </div>
      <ul className="recent">
        {runs.slice(0, 4).map((run) => (
          <li key={run.run_id}>
            <div>
              <strong>{mode(run)}</strong>
              <p>{formatIst(run.started_at)}</p>
            </div>
            <State run={run} />
          </li>
        ))}
      </ul>
      {runs.length < 3 && (
        <p className="note">
          A refresh updates titles and categories. Sellers can search the published catalog while
          the next update runs.
        </p>
      )}
    </section>
  );
}

export function History({ runs }: { runs: CatalogRun[] }) {
  const [filter, setFilter] = useState('all');
  const visible = runs.filter(
    (run) => filter === 'all' || (filter === 'active' ? isActive(run) : run.status === filter),
  );
  return (
    <>
      <div className="heading">
        <div>
          <h1>Run history</h1>
          <p>Inspect the latest 20 refreshes and rebuilds. All times are in IST.</p>
        </div>
        <label className="select">
          Status
          <select value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="all">All runs</option>
            <option value="active">In progress</option>
            <option value="succeeded">Succeeded</option>
            <option value="failed">Failed</option>
            <option value="interrupted">Interrupted</option>
            <option value="cancelled">Cancelled</option>
          </select>
        </label>
      </div>
      <section aria-label="Catalog runs" className="panel flush">
        {visible.length === 0 && (
          <div className="empty">
            <h2>{runs.length ? 'No matching runs' : 'No runs yet'}</h2>
            {runs.length ? (
              <button className="secondary" onClick={() => setFilter('all')}>
                Show all runs
              </button>
            ) : (
              <a className="link" href="#overview">
                Go to overview <Icon name="arrow" />
              </a>
            )}
          </div>
        )}
        {visible.map((run) => (
          <details key={run.run_id}>
            <summary>
              <span className="identity">
                <Icon name={run.mode === 'refresh' ? 'refresh' : 'database'} />
                {mode(run)}
              </span>
              <span>{formatIst(run.started_at)}</span>
              <span>{run.seen.toLocaleString('en-IN')} rows read</span>
              <State run={run} />
              <Icon name="expand" />
            </summary>
            <div className="expanded">
              <RunFacts run={run} />
              <p className="note">
                Run ID <code>{run.run_id}</code>
              </p>
            </div>
          </details>
        ))}
      </section>
    </>
  );
}
