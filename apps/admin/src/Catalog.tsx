import { useEffect, useRef, useState } from 'react';
import type { Api, CatalogStatus } from '@onbusiness/api-client';
import { formatIst, useCatalog } from './catalogState';
import { Icon } from './Icon';
import { History, RecentRuns, RunPanel } from './Runs';
import { TenderPreview } from './TenderPreview';

const sections = [
  ['overview', 'Overview', 'overview'],
  ['tenders', 'Open tenders', 'document'],
  ['history', 'Run history', 'history'],
] as const;

function locationSection() {
  return sections.find(([id]) => location.hash === '#' + id)?.[0] ?? 'overview';
}

export function Brand() {
  return (
    <a href="#overview" className="brand" aria-label="OnBusiness admin home">
      <svg width="34" height="34" viewBox="0 0 34 34" fill="none" aria-hidden="true">
        <rect width="34" height="34" rx="10" fill="currentColor" />
        <path
          d="m7 12 10-5 10 5-10 5zM7 17l10 5 10-5M7 22l10 5 10-5"
          stroke="var(--color-on-primary)"
          strokeWidth="2.25"
          strokeLinejoin="round"
          strokeLinecap="round"
        />
      </svg>
      OnBusiness <span>Admin</span>
    </a>
  );
}

export function Catalog({
  api,
  publicApi = api,
  account,
  signIn,
}: {
  signIn?: () => void;
  api: Api;
  publicApi?: Api;
  account?: { username: string; logout: () => void };
}) {
  const [selectedSection, setSection] = useState(locationSection);
  const section = signIn && selectedSection === 'history' ? 'overview' : selectedSection;
  const { data, active, busy, checking, load, execute, readError, writeError, dismissError } =
    useCatalog(api);
  const [rebuild, setRebuild] = useState(false);
  const [cancelId, setCancelId] = useState<string | null>(null);
  const current = data?.status.current_run;
  const shown = current ?? data?.runs[0];
  const blocked = !!busy || !!readError;
  const hour = data?.status.daily_refresh_hour_ist;
  const schedule =
    hour == null
      ? 'Refresh from GeM daily to keep seller searches up to date.'
      : `Daily GeM refresh scheduled for ${String(hour).padStart(2, '0')}:00 IST.`;
  const close = () => {
    setRebuild(false);
    setCancelId(null);
  };

  useEffect(() => {
    const onNavigation = () => {
      if (location.hash === '#content') return;
      document.getElementById('content')?.focus();
      close();
      setSection(locationSection());
      void load();
    };
    window.addEventListener('hashchange', onNavigation);
    return () => window.removeEventListener('hashchange', onNavigation);
  }, [load]);

  useEffect(() => {
    // Do not carry a confirmation over to a different run.
    if (active || readError) setRebuild(false);
    if (readError || current?.run_id !== cancelId || current?.status !== 'running')
      setCancelId(null);
  }, [active, current, cancelId, readError]);

  return (
    <>
      <a
        className="skip"
        href="#content"
        onClick={(event) => {
          event.preventDefault();
          document.getElementById('content')?.focus();
        }}
      >
        Skip to content
      </a>
      <header>
        <div className="shell topbar">
          <Brand />
          <nav aria-label="Catalog">
            {sections
              .filter(([id]) => !signIn || id !== 'history')
              .map(([id, label, icon]) => (
                <a key={id} href={'#' + id} aria-current={section === id ? 'page' : undefined}>
                  <Icon name={icon} />
                  {label}
                </a>
              ))}
          </nav>
          <div className="session">
            <button
              className="check"
              disabled={checking || !!busy}
              onClick={() => void load()}
              aria-label="Check catalog status"
              title="Check catalog status without starting a refresh"
            >
              <span className={readError ? 'lost' : 'connected'}>
                {readError ? 'Offline' : !data ? 'Checking' : 'Connected'}
              </span>
              <Icon name="refresh" size={16} />
            </button>
            {account && (
              <>
                <span className="username" title={account.username}>
                  {account.username}
                </span>
                <button
                  className="secondary"
                  onClick={account.logout}
                  aria-label="Sign out"
                  title="Sign out"
                >
                  <Icon name="exit" />
                </button>
              </>
            )}
          </div>
        </div>
      </header>
      <main className="shell" id="content" tabIndex={-1}>
        {readError && (
          <div className="banner error" role="alert">
            <Icon name="warning" />
            <span>
              {readError} {data && 'Showing the previous status.'}
            </span>
            <button className="secondary" disabled={checking} onClick={() => void load()}>
              Retry
            </button>
          </div>
        )}
        {writeError && (
          <div className="banner error" role="alert">
            <Icon name="warning" />
            <span>{writeError}</span>
            <button className="secondary" aria-label="Dismiss" onClick={dismissError}>
              <Icon name="close" />
            </button>
          </div>
        )}
        {!data ? (
          !readError && (
            <p role="status" className="empty">
              Loading catalog…
            </p>
          )
        ) : section === 'history' ? (
          <History runs={data.runs} />
        ) : section === 'tenders' ? (
          <TenderPreview api={publicApi} version={data.status.catalog_version} />
        ) : (
          <>
            <div className="heading">
              <div>
                <h1>Tender catalog</h1>
                <p>{active ? 'Checking run progress every 3 seconds.' : schedule}</p>
              </div>
              {signIn ? (
                <div className="actions">
                  <a href="/" className="link">
                    Search tenders
                  </a>
                  <button className="secondary" onClick={signIn}>
                    Sign in to manage
                  </button>
                </div>
              ) : (
                <div className="actions">
                  <button
                    className="secondary"
                    disabled={blocked || active}
                    onClick={() => setRebuild(true)}
                  >
                    <Icon name="database" />
                    {busy === 'rebuild' ? 'Starting rebuild…' : 'Full index rebuild'}
                  </button>
                  <button
                    disabled={blocked || active}
                    onClick={() => void execute({ action: 'refresh' })}
                  >
                    <Icon name="refresh" />
                    {busy === 'refresh' ? 'Starting refresh…' : 'Refresh GeM and update index'}
                  </button>
                </div>
              )}
            </div>

            <Summary status={data.status} />
            {signIn ? (
              <TenderPreview api={publicApi} version={data.status.catalog_version} />
            ) : shown ? (
              <div className="columns">
                <RunPanel
                  run={shown}
                  blocked={blocked}
                  cancel={() => setCancelId(shown.run_id)}
                  resume={() => void execute({ action: 'resume', id: shown.run_id })}
                />
                <RecentRuns runs={data.runs} />
              </div>
            ) : (
              <section className="panel empty">
                <Icon name="document" size={40} />
                <h2>Ready for your first refresh</h2>
                <p>
                  Use “Refresh GeM and update index” to import open bids and make their titles and
                  categories searchable. Run progress will appear here.
                </p>
              </section>
            )}
            {!signIn &&
              !blocked &&
              (rebuild || (current?.run_id === cancelId && current?.status === 'running')) && (
                <Confirm
                  action={rebuild ? 'rebuild' : 'cancel'}
                  close={close}
                  submit={() => {
                    close();
                    if (rebuild) void execute({ action: 'rebuild' });
                    else if (cancelId) void execute({ action: 'cancel', id: cancelId });
                  }}
                />
              )}
          </>
        )}
      </main>
    </>
  );
}

function Summary({ status }: { status: CatalogStatus }) {
  const fresh = status.last_successful_refresh_at;
  return (
    <>
      {status.stale && fresh && (
        <p role="alert" className="banner warning" data-testid="stale">
          <Icon name="warning" />
          No refresh has completed in the last 24 hours. Seller searches may show closed tenders or
          miss new ones.
        </p>
      )}
      <section className="summary panel" aria-label="Published catalog">
        <div>
          <h2>
            <Icon name="document" />
            Open tenders
          </h2>
          <strong data-testid="open-tenders">{status.open_tenders.toLocaleString('en-IN')}</strong>
          <a className="link" href="#tenders">
            View tenders <Icon name="arrow" size={16} />
          </a>
        </div>
        <div>
          <h2>
            <Icon name="time" />
            Latest catalog check
          </h2>
          <strong className="date" data-testid="last-refresh">
            {formatIst(status.last_incremental_at ?? fresh)}
          </strong>
          {!fresh || status.stale ? (
            <span className={`badge ${status.stale ? 'interrupted' : ''}`}>
              {!fresh ? 'Awaiting first refresh' : 'Full refresh overdue'}
            </span>
          ) : (
            <p>Full refresh · {formatIst(fresh)}</p>
          )}
        </div>
        <div>
          <h2>
            <Icon name="database" />
            Catalog version
          </h2>
          <strong>{status.catalog_version ? 'v' + status.catalog_version : 'Unpublished'}</strong>
          <p data-testid="index-version">
            {status.index_version ? (
              <>
                Index <code>{status.index_version}</code>
              </>
            ) : (
              'No search index yet'
            )}
          </p>
        </div>
      </section>
    </>
  );
}

function Confirm({
  action,
  close,
  submit,
}: {
  action: 'rebuild' | 'cancel';
  close: () => void;
  submit: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [text, setText] = useState('');
  const [final, setFinal] = useState(false);
  const back = useRef<HTMLButtonElement>(null);
  const stopping = action === 'cancel';
  useEffect(() => {
    const el = dialog.current!;
    if (el.showModal) el.showModal();
    else el.open = true;
    return () => el.close?.();
  }, []);
  useEffect(() => {
    if (final || stopping) back.current?.focus();
  }, [final, stopping]);

  return (
    <dialog ref={dialog} aria-labelledby="confirm-title" onCancel={close}>
      <h2 id="confirm-title">
        {stopping
          ? 'Stop this run safely?'
          : final
            ? 'Start the full rebuild now?'
            : 'Full index rebuild'}
      </h2>
      {stopping ? (
        <p>The run will stop after the current step. The published catalog will stay available.</p>
      ) : (
        <p>
          A rebuild reads and indexes every open tender again. This takes longer than a daily
          refresh. Sellers can keep searching the current catalog.
        </p>
      )}
      {!stopping && !final && (
        <>
          <label htmlFor="rebuild-confirm">Type REBUILD to continue</label>
          <input
            id="rebuild-confirm"
            autoComplete="off"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </>
      )}
      <div className="actions">
        <button className="secondary" ref={back} onClick={close}>
          {stopping ? 'Keep running' : final ? 'Go back' : 'Cancel'}
        </button>
        {!stopping && !final ? (
          <button disabled={text !== 'REBUILD'} onClick={() => setFinal(true)}>
            Continue
          </button>
        ) : (
          <button className="danger" onClick={submit}>
            {stopping ? 'Stop run' : 'Start full rebuild'}
          </button>
        )}
      </div>
    </dialog>
  );
}
