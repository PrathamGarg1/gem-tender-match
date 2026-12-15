import createClient, { type Middleware } from 'openapi-fetch';
import type { components, paths } from './schema';

export type { components, paths } from './schema';

type Schemas = components['schemas'];
export type TenderSummary = Schemas['TenderSummary'];
export type TenderFeedResponse = Schemas['TenderFeedResponse'];
export type SearchRequest = Schemas['SearchRequest'];
export type SearchResponse = Schemas['SearchResponse'];
export type SearchCandidate = Schemas['SearchCandidate'];

/** A listing may close while a page is open, even without a catalog publication. */
export function openListings<T extends { end_at: string | null; is_open?: boolean }>(
  rows: readonly T[],
  now = Date.now(),
) {
  let nextClose = Infinity;
  let expired = false;
  const items = rows.filter((row) => {
    if (row.is_open === false) return false;
    const end = row.end_at ? Date.parse(row.end_at) : NaN;
    if (!Number.isFinite(end)) return true;
    if (end <= now) {
      expired = true;
      return false;
    }
    nextClose = Math.min(nextClose, end);
    return true;
  });
  return { items, nextClose, expired };
}

export type TenderDetail = Schemas['TenderDetail'];
export type TenderReadStatus = Schemas['TenderReadStatus'];
export type APIError = Schemas['APIError'];
export type AnalysisJob = Schemas['AnalysisJob'];
export type AnalysisJobStart = Schemas['AnalysisJobStart'];
export type AnalysisCandidate = Schemas['AnalysisCandidate'];
export type SellerPreferences = Schemas['SellerPreferences'];
export type RankingResponse = Schemas['RankingResponse'];
/** @deprecated Use RankingResponse.recommendations for the full shortlist. */
export type BestThreeResponse = Schemas['BestThreeResponse'];
export type Recommendation = Schemas['Recommendation'];
export type LabelledRequirement = Schemas['LabelledRequirement'];
export type EvidenceReference = Schemas['EvidenceReference'];
export type TenderAttachment = Schemas['TenderAttachment'];
export type TenderItem = Schemas['TenderItem'];
export type DeliveryPlace = Schemas['DeliveryPlace'];
export type SpecialRequirement = Schemas['SpecialRequirement'];
export type CatalogRun = Schemas['CatalogRun'];
export type CatalogRunList = Schemas['CatalogRunList'];
export type CatalogStatus = Schemas['CatalogStatus'];
export type AdminMe = Schemas['AdminMe'];
export type NotificationRegistration = Schemas['NotificationRegistration'];
export type NotificationRegistrationResult = Schemas['NotificationRegistrationResult'];

export class ApiClientError extends Error {
  readonly status: number;
  readonly code: string;
  readonly retryable: boolean;
  readonly retryAfterSeconds: number | null;

  constructor(status: number, error: Partial<APIError> | undefined) {
    super(error?.message ?? `Request failed with status ${status}`);
    this.name = 'ApiClientError';
    this.status = status;
    this.code = error?.code ?? (status === 0 ? 'network_error' : 'http_error');
    this.retryable = error?.retryable ?? (status === 0 || status >= 500);
    this.retryAfterSeconds = error?.retry_after_seconds ?? null;
  }
}

export interface ClientOptions {
  baseUrl: string;
  fetch?: typeof fetch;
  timeoutMs?: number;
  rankTimeoutMs?: number;
  getAccessToken?: () => Promise<string | null> | string | null;
}

function unwrap<T>(result: { data?: T; error?: unknown; response: Response }): T {
  if (result.error !== undefined || result.data === undefined) {
    const envelope = result.error as { error?: Partial<APIError> } | undefined;
    throw new ApiClientError(result.response.status, envelope?.error);
  }
  return result.data;
}

export function createApi(options: ClientOptions) {
  const timeoutMs = options.timeoutMs ?? 15000;
  const baseFetch = options.fetch ?? globalThis.fetch.bind(globalThis);
  const timedFetch = async (
    input: Parameters<typeof fetch>[0],
    init?: RequestInit,
    browseBody?: string,
  ): Promise<Response> => {
    const controller = new AbortController();
    const url = typeof input === 'string' ? input : 'url' in input ? input.url : input.href;
    const timeout = /\/analysis-jobs\/[^/]+\/rank(?:[?#]|$)/.test(url)
      ? (options.rankTimeoutMs ?? timeoutMs)
      : timeoutMs;
    const signal =
      init?.signal ?? (typeof input === 'object' && 'signal' in input ? input.signal : undefined);
    const abort = () => controller.abort();
    if (signal?.aborted) abort();
    else signal?.addEventListener('abort', abort, { once: true });
    const timer = setTimeout(abort, timeout);
    try {
      const method =
        init?.method ?? (typeof input === 'object' && 'method' in input ? input.method : 'GET');
      // One retry for a dropped connection, within the original deadline. The
      // read-only POST uses fresh JSON on retry. Cloning a Request before the
      // first send can convert its body to a stream in Chromium.
      const readOnly = method === 'GET' || method === 'HEAD' || browseBody !== undefined;
      const requestInit = { ...init, signal: controller.signal };
      try {
        return await baseFetch(input, requestInit);
      } catch (error) {
        if (!readOnly || controller.signal.aborted || !(error instanceof TypeError)) throw error;
        await new Promise((resolve) => setTimeout(resolve, 200));
        if (controller.signal.aborted) throw error;
        if (browseBody !== undefined && typeof input === 'object' && 'headers' in input) {
          const retry = new Request(input.url, {
            method,
            body: browseBody,
            headers: input.headers,
            credentials: input.credentials,
          });
          return await baseFetch(retry, requestInit);
        }
        return await baseFetch(input, requestInit);
      }
    } catch (error) {
      throw new ApiClientError(0, {
        code: controller.signal.aborted ? 'timeout' : 'network_error',
        message: controller.signal.aborted ? 'The request timed out.' : 'Network unavailable.',
        retryable: true,
      });
    } finally {
      clearTimeout(timer);
      signal?.removeEventListener('abort', abort);
    }
  };
  const client = createClient<paths>({ baseUrl: options.baseUrl, fetch: timedFetch });
  if (options.getAccessToken) {
    const getToken = options.getAccessToken;
    const auth: Middleware = {
      async onRequest({ request }) {
        const token = await getToken();
        if (token) request.headers.set('Authorization', `Bearer ${token}`);
        return request;
      },
    };
    client.use(auth);
  }

  return {
    raw: client,
    async live() {
      return unwrap(await client.GET('/v1/health/live'));
    },
    /** Public files on the API origin. Never forward account or job tokens to these requests. */
    async androidDownload(signal?: AbortSignal): Promise<string | null> {
      const origin = new URL(options.baseUrl).origin;
      const init: RequestInit = { signal, credentials: 'omit', redirect: 'error' };
      const config = await timedFetch(origin + '/.well-known/assetlinks.json', init);
      if (!config.ok) return null;
      const links: unknown = await config.json();
      if (
        !Array.isArray(links) ||
        !links.some(
          (entry) =>
            entry?.relation?.includes('delegate_permission/common.handle_all_urls') &&
            entry?.target?.namespace === 'android_app' &&
            entry.target.package_name === 'in.onbusiness.gemtendermatch' &&
            Array.isArray(entry.target.sha256_cert_fingerprints) &&
            entry.target.sha256_cert_fingerprints.some(
              (cert: unknown) =>
                typeof cert === 'string' && /^(?:[A-F0-9]{2}:){31}[A-F0-9]{2}$/i.test(cert),
            ),
        )
      )
        return null;
      const url = origin + '/downloads/onbusiness-tenders.apk';
      const apk = await timedFetch(url, { ...init, method: 'HEAD' });
      return apk.ok &&
        apk.headers.get('Content-Type') === 'application/vnd.android.package-archive' &&
        Number(apk.headers.get('Content-Length')) > 0
        ? url
        : null;
    },
    async feed(params: {
      cursor?: string | null;
      limit?: number;
      sort?: 'closing_soon' | 'newest';
    }) {
      return unwrap(
        await client.GET('/v1/tenders', {
          params: {
            query: {
              cursor: params.cursor ?? undefined,
              limit: params.limit ?? 50,
              sort: params.sort ?? 'closing_soon',
            },
          },
        }),
      );
    },
    async search(body: SearchRequest, idempotencyKey?: string) {
      return unwrap(
        await client.POST('/v1/search', {
          body,
          ...(body.start_analysis === false && !idempotencyKey
            ? { fetch: (input: Request) => timedFetch(input, undefined, JSON.stringify(body)) }
            : {}),
          params: { header: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {} },
        }),
      );
    },
    async job(jobId: string, jobToken: string) {
      return unwrap(
        await client.GET('/v1/analysis-jobs/{job_id}', {
          params: { path: { job_id: jobId }, header: { 'X-Job-Token': jobToken } },
        }),
      );
    },
    async rank(jobId: string, jobToken: string, preferences: SellerPreferences) {
      return unwrap(
        await client.POST('/v1/analysis-jobs/{job_id}/rank', {
          body: preferences,
          params: { path: { job_id: jobId }, header: { 'X-Job-Token': jobToken } },
        }),
      );
    },
    async registerNotification(
      jobId: string,
      jobToken: string,
      registration: NotificationRegistration,
    ) {
      return unwrap(
        await client.PUT('/v1/analysis-jobs/{job_id}/notification', {
          body: registration,
          params: { path: { job_id: jobId }, header: { 'X-Job-Token': jobToken } },
        }),
      );
    },
    async unregisterNotification(jobId: string, jobToken: string): Promise<void> {
      const result = await client.DELETE('/v1/analysis-jobs/{job_id}/notification', {
        params: { path: { job_id: jobId }, header: { 'X-Job-Token': jobToken } },
      });
      if (!result.response.ok) unwrap(result);
    },
    async adminMe() {
      return unwrap(await client.GET('/v1/admin/me'));
    },
    async catalogRuns() {
      return unwrap(await client.GET('/v1/admin/catalog-runs'));
    },
    async catalogRun(runId: string) {
      return unwrap(
        await client.GET('/v1/admin/catalog-runs/{run_id}', {
          params: { path: { run_id: runId } },
        }),
      );
    },
    async startRefresh(idempotencyKey: string) {
      return unwrap(
        await client.POST('/v1/admin/catalog/refresh', {
          params: { header: { 'Idempotency-Key': idempotencyKey } },
        }),
      );
    },
    async startRebuild(idempotencyKey: string) {
      return unwrap(
        await client.POST('/v1/admin/catalog/rebuild', {
          body: { confirmation: 'REBUILD' },
          params: { header: { 'Idempotency-Key': idempotencyKey } },
        }),
      );
    },
    async cancelRun(runId: string) {
      return unwrap(
        await client.POST('/v1/admin/catalog-runs/{run_id}/cancel', {
          params: { path: { run_id: runId } },
        }),
      );
    },
    async resumeRun(runId: string) {
      return unwrap(
        await client.POST('/v1/admin/catalog-runs/{run_id}/resume', {
          params: { path: { run_id: runId } },
        }),
      );
    },
    async tender(bidNumber: string) {
      return unwrap(
        await client.GET('/v1/tenders/{bid_number}', {
          params: { path: { bid_number: bidNumber } },
        }),
      );
    },
  };
}

export type Api = ReturnType<typeof createApi>;
