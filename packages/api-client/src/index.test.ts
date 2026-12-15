import { describe, expect, it } from 'vitest';
import openapi from '../openapi.json';
import { ApiClientError, createApi, openListings } from './index';

it('uses the same open cutoff for feed and search rows and keeps undated tenders', () => {
  const now = Date.parse('2030-01-01T12:00:00+05:30');
  const rows = [
    { end_at: '2030-01-01T06:30:00Z' },
    { end_at: '2030-01-01T06:30:01Z', is_open: false },
    { end_at: null },
    { end_at: '2030-01-01T06:31:00Z' },
    { end_at: '2030-01-01T12:00:02+05:30' },
  ];
  expect(openListings(rows.slice(1), now).expired).toBe(false);
  expect(openListings(rows, now)).toEqual({
    items: rows.slice(2),
    nextClose: now + 2000,
    expired: true,
  });
  expect(openListings(rows, now + 60000)).toEqual({
    items: [rows[2]],
    nextClose: Infinity,
    expired: true,
  });
});

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

describe('api client', () => {
  it('targets only paths present in the committed OpenAPI document', () => {
    const paths = Object.keys((openapi as { paths: Record<string, unknown> }).paths);
    expect(paths).toContain('/v1/search');
    expect(paths).toContain('/v1/tenders');
    expect(paths).toContain('/v1/tenders/{bid_number}');
  });

  it('sends Idempotency-Key and parses search responses', async () => {
    let seen: Request | undefined;
    const api = createApi({
      baseUrl: 'https://api.example.test',
      fetch: async (input) => {
        seen = input as Request;
        return jsonResponse(200, {
          catalog_version: 3,
          took_ms: 4,
          candidates: [],
          analysis_job: null,
        });
      },
    });
    const result = await api.search(
      { query: 'RO plant', limit: 50, start_analysis: false },
      '2f1f7a0c-1234-4c4c-8d8d-0123456789ab',
    );
    expect(result.catalog_version).toBe(3);
    expect(seen?.headers.get('Idempotency-Key')).toBe('2f1f7a0c-1234-4c4c-8d8d-0123456789ab');
  });

  it('maps the error envelope to ApiClientError', async () => {
    const api = createApi({
      baseUrl: 'https://api.example.test',
      fetch: async () =>
        jsonResponse(429, {
          error: { code: 'queue_full', message: 'busy', retryable: true, retry_after_seconds: 30 },
        }),
    });
    await expect(api.feed({})).rejects.toMatchObject({
      code: 'queue_full',
      status: 429,
      retryAfterSeconds: 30,
    });
  });

  it('registers and removes notifications with the job token', async () => {
    const seen: Request[] = [];
    const api = createApi({
      baseUrl: 'https://api.example.test',
      fetch: async (input) => {
        const request = input as Request;
        seen.push(request);
        return request.method === 'DELETE'
          ? new Response(null, { status: 204 })
          : jsonResponse(200, { registered: true, expires_at: '2026-12-14T00:00:00Z' });
      },
    });
    await api.registerNotification('job-1', 'secret', {
      platform: 'android',
      native_device_token: 'device-token',
    });
    await api.unregisterNotification('job-1', 'secret');
    expect(seen.map((r) => [r.method, new URL(r.url).pathname])).toEqual([
      ['PUT', '/v1/analysis-jobs/job-1/notification'],
      ['DELETE', '/v1/analysis-jobs/job-1/notification'],
    ]);
    expect(seen.every((r) => r.headers.get('X-Job-Token') === 'secret')).toBe(true);
  });

  it('raises the error envelope when notification removal fails', async () => {
    const api = createApi({
      baseUrl: 'https://api.example.test',
      fetch: async () =>
        jsonResponse(404, {
          error: { code: 'job_not_found', message: 'gone', retryable: false },
        }),
    });
    await expect(api.unregisterNotification('job-1', 'secret')).rejects.toMatchObject({
      code: 'job_not_found',
    });
  });

  it('reports network failures as retryable', async () => {
    const api = createApi({
      baseUrl: 'https://api.example.test',
      fetch: async () => {
        throw new TypeError('offline');
      },
    });
    const error = await api.live().catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiClientError);
    expect((error as ApiClientError).code).toBe('network_error');
    expect((error as ApiClientError).retryable).toBe(true);
  });
});

it('allows the rank call its own timeout while limiting normal requests', async () => {
  const api = createApi({
    baseUrl: 'https://api.example.test',
    timeoutMs: 5,
    rankTimeoutMs: 1000,
    fetch: async (_input, init) => {
      await new Promise<void>((resolve, reject) => {
        const timer = setTimeout(resolve, 35);
        init?.signal?.addEventListener('abort', () => {
          clearTimeout(timer);
          reject(new Error('timeout'));
        });
      });
      return jsonResponse(200, { status: 'complete', recommendations: [] });
    },
  });
  await expect(api.live()).rejects.toMatchObject({ code: 'timeout' });
  await expect(api.rank('job-1', 'token', {})).resolves.toMatchObject({ status: 'complete' });
});
