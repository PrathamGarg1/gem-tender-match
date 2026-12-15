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
  it('offers the signed update on the web only with a valid association and an available APK', async () => {
    const target = {
      namespace: 'android_app',
      package_name: 'in.onbusiness.gemtendermatch',
      sha256_cert_fingerprints: ['FA:CE'],
    };
    const endpoint = 'https://api.example.test';
    const requests: string[] = [];
    let size = 0;
    const api = createApi({
      baseUrl: endpoint + '/',
      getAccessToken: () => 'unused',
      fetch: async (input, init) => {
        const req = new Request(input, init);
        expect(req.headers.has('Authorization')).toBe(false);
        expect(req.credentials).toBe('omit');
        expect(req.redirect).toBe('error');
        requests.push(req.method);
        if (req.method === 'GET') {
          expect(req.url).toBe(endpoint + '/.well-known/assetlinks.json');
          return jsonResponse(200, [
            { target, relation: ['delegate_permission/common.handle_all_urls'] },
          ]);
        }
        return new Response(null, {
          headers: {
            'Content-Type': 'application/vnd.android.package-archive',
            'Content-Length': String(size),
          },
        });
      },
    });
    expect(await api.androidDownload()).toBeNull();
    target.sha256_cert_fingerprints = [Array(32).fill('FD').join(':')];
    expect(await api.androidDownload()).toBeNull();
    size = 125;
    expect(await api.androidDownload()).toBe(endpoint + '/downloads/onbusiness-tenders.apk');
    expect(requests).toEqual(['GET', 'GET', 'HEAD', 'GET', 'HEAD']);
  });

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

  it('retries a dropped connection once for reads and recreates a consumed browse body', async () => {
    const seen: string[] = [];
    const api = createApi({
      baseUrl: 'https://api.example.test',
      fetch: async (input) => {
        const request = input as Request;
        seen.push(request.method === 'GET' ? 'read' : await request.text());
        if (seen.length % 2) throw new TypeError('network disconnected');
        return jsonResponse(200, { status: 'ok' });
      },
    });
    await api.live();
    await api.search({ query: 'RO plant', limit: 50, start_analysis: false });
    expect(seen.slice(0, 2)).toEqual(['read', 'read']);
    expect(seen).toHaveLength(4);
    expect(seen[2]).toEqual(seen[3]);
    expect(JSON.parse(seen[3]!)).toEqual({ query: 'RO plant', limit: 50, start_analysis: false });
  });

  it('does not replay a paid search, a notification write or an HTTP error', async () => {
    const methods: string[] = [];
    const api = createApi({
      baseUrl: 'https://api.example.test',
      fetch: async (input) => {
        const method = (input as Request).method;
        methods.push(method);
        if (method === 'GET') return jsonResponse(503, { error: { code: 'unavailable' } });
        throw new TypeError('connection lost');
      },
    });
    await expect(
      api.search({ query: 'RO', limit: 50, start_analysis: true }, 'job-key'),
    ).rejects.toMatchObject({ code: 'network_error' });
    await expect(api.unregisterNotification('id', 'key')).rejects.toMatchObject({
      code: 'network_error',
    });
    await expect(api.live()).rejects.toMatchObject({ code: 'unavailable' });
    expect(methods).toEqual(['POST', 'DELETE', 'GET']);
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
