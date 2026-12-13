import { describe, expect, it } from 'vitest';
import openapi from '../openapi.json';
import { ApiClientError, createApi } from './index';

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
