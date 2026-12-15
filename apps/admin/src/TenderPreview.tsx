import { useEffect, useState, useRef } from 'react';
import {
  openListings,
  type Api,
  type SearchCandidate,
  type TenderFeedResponse,
} from '@onbusiness/api-client';
import { formatIst, message } from './catalogState';
import { Icon } from './Icon';

type Sort = 'closing_soon' | 'newest';
type Result = {
  items: (TenderFeedResponse['items'][number] | SearchCandidate)[];
  version: number;
  next: string | null;
};

export function TenderPreview({ api, version }: { api: Api; version: number }) {
  const [draft, setDraft] = useState('');
  const [query, setQuery] = useState('');
  const [sort, setSort] = useState<Sort>('closing_soon');
  // A cursor only belongs to one published catalog and sort order.
  const [pagination, setPagination] = useState<{ version: number; cursors: string[] }>({
    version,
    cursors: [],
  });
  const pages = pagination.version === version ? pagination.cursors : [];
  const setPages = (cursors: string[]) => setPagination({ version, cursors });
  const preview = useRef<HTMLElement>(null);
  const navigate = (cursors: string[]) => {
    setPages(cursors);
    preview.current?.focus();
  };
  const [retry, setRetry] = useState(0);
  const [result, setResult] = useState<Result | null>(null);
  const [error, setError] = useState('');
  const cursor = pages.at(-1);
  const { items, nextClose } = openListings(result?.items ?? []);

  useEffect(() => {
    if (!Number.isFinite(nextClose)) return;
    const delay = nextClose - Date.now();
    if (delay > 2147483647) return;
    const timer = setTimeout(() => setRetry((n) => n + 1), Math.max(1, delay));
    return () => clearTimeout(timer);
  }, [nextClose]);

  useEffect(() => {
    let current = true;
    setError('');
    setResult(null);
    async function request(): Promise<Result> {
      if (query) {
        const matches = await api.search({ query, limit: 50, start_analysis: false });
        return { items: matches.candidates, version: matches.catalog_version, next: null };
      }
      const feed = await api.feed({ cursor, sort, limit: 20 });
      return { items: feed.items, version: feed.catalog_version, next: feed.next_cursor };
    }
    void request().then(
      (data) => {
        if (current) setResult(data);
      },
      (e) => {
        if (current) setError(message(e));
      },
    );
    return () => {
      current = false;
    };
  }, [api, query, sort, cursor, version, retry]);

  const reset = () => {
    setDraft('');
    setQuery('');
    setPages([]);
  };
  return (
    <>
      <div className="heading">
        <div>
          <h1>Open tenders</h1>
          <p>
            Preview the seller feed or search for up to 50 matches. This preview skips document
            analysis.
          </p>
        </div>
      </div>
      <section ref={preview} tabIndex={-1} className="panel flush" aria-label="Tender preview">
        <div className="tools">
          <form
            role="search"
            onSubmit={(e) => {
              e.preventDefault();
              if (draft.trim().length < 2) return;
              setQuery(draft.trim());
              setPages([]);
              setRetry((n) => n + 1);
            }}
          >
            <label className="search">
              <Icon name="search" />
              <input
                type="search"
                minLength={2}
                maxLength={200}
                value={draft}
                aria-label="Search tender titles and categories"
                placeholder="Product or category"
                onChange={(e) => setDraft(e.target.value)}
              />
            </label>
            <button type="submit" disabled={draft.trim().length < 2}>
              Search
            </button>
          </form>
          {query ? (
            <button className="secondary" onClick={reset}>
              Clear search <Icon name="close" size={16} />
            </button>
          ) : (
            <label className="select">
              Sort by
              <select
                value={sort}
                onChange={(e) => {
                  setSort(e.target.value as Sort);
                  setPages([]);
                }}
              >
                <option value="closing_soon">Closing soon</option>
                <option value="newest">Newest</option>
              </select>
            </label>
          )}
        </div>
        {error ? (
          <div className="banner error" role="alert">
            {error}
            <button className="secondary" onClick={() => setRetry((n) => n + 1)}>
              Retry
            </button>
          </div>
        ) : !result ? (
          <p role="status" className="empty">
            Loading tenders…
          </p>
        ) : !items.length ? (
          <div className="empty" role="status">
            <h2>{query ? 'No matches for “' + query + '”' : 'No open tenders'}</h2>
            {query ? (
              <p>Try a different product or category.</p>
            ) : (
              <a className="link" href="#overview">
                Check catalog status <Icon name="arrow" />
              </a>
            )}
          </div>
        ) : (
          <>
            <div className="results-info" role="status">
              <strong>
                {items.length} {query ? 'matches for “' + query + '”' : 'tenders'}
              </strong>
              <span>Catalog v{result.version}</span>
            </div>
            <ul className="tenders">
              {items.map((tender) => (
                <li key={tender.bid_number}>
                  <div>
                    <h2>{tender.title}</h2>
                    <p>
                      <code>{tender.bid_number}</code> {tender.department || tender.ministry}
                    </p>
                  </div>
                  <div>
                    <p>Quantity</p>
                    <strong>{tender.quantity?.toLocaleString('en-IN') ?? 'Unknown'}</strong>
                  </div>
                  <div>
                    <p>Closes</p>
                    <strong>{tender.end_at ? formatIst(tender.end_at) : 'Not listed'}</strong>
                  </div>
                </li>
              ))}
            </ul>
          </>
        )}
        {!query && (pages.length > 0 || result?.next) && (
          <div className="pagination">
            <button
              className="secondary"
              disabled={!pages.length}
              onClick={() => navigate(pages.slice(0, -1))}
            >
              Previous
            </button>
            Page {pages.length + 1}
            <button
              className="secondary"
              disabled={!result?.next}
              onClick={() => {
                if (result?.next) navigate([...pages, result.next]);
              }}
            >
              Next
            </button>
          </div>
        )}
      </section>
    </>
  );
}
