import createClient, { type Middleware } from 'openapi-fetch';
import type { components, paths } from './schema';

export type { components, paths } from './schema';

type Schemas = components['schemas'];
export type TenderSummary = Schemas['TenderSummary'];
export type TenderFeedResponse = Schemas['TenderFeedResponse'];
export type SearchRequest = Schemas['SearchRequest'];
export type SearchResponse = Schemas['SearchResponse'];
export type SearchCandidate = Schemas['SearchCandidate'];
export type TenderDetail = Schemas['TenderDetail'];
export type TenderReadStatus = Schemas['TenderReadStatus'];
export type APIError = Schemas['APIError'];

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
  const timedFetch: typeof fetch = async (input, init) => {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
      return await baseFetch(input, { ...init, signal: init?.signal ?? controller.signal });
    } catch (error) {
      throw new ApiClientError(0, {
        code: controller.signal.aborted ? 'timeout' : 'network_error',
        message: controller.signal.aborted ? 'The request timed out.' : 'Network unavailable.',
        retryable: true,
      });
    } finally {
      clearTimeout(timer);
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
          params: { header: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {} },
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
