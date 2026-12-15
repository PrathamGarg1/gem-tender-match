import * as SecureStore from 'expo-secure-store';
import { config } from '../src/config';
import * as Notifications from 'expo-notifications';
import {
  ApiClientError,
  type AnalysisJob,
  type Api,
  type RankingResponse,
  type Recommendation,
  type SearchCandidate,
  type TenderSummary,
} from '@onbusiness/api-client';

export type FakeApi = {
  [K in keyof Api]: Api[K] extends (...args: infer A) => infer R ? jest.Mock<R, A> : Api[K];
};

export function installApi(): FakeApi {
  const api = {
    raw: {} as Api['raw'],
    live: jest.fn(),
    feed: jest.fn(async () => ({
      items: [summary(1), summary(2)],
      next_cursor: null,
      catalog_version: 3,
      last_refreshed_at: new Date(Date.now() - 3 * 3600 * 1000).toISOString(),
    })),
    search: jest.fn(),
    job: jest.fn(),
    rank: jest.fn(),
    tender: jest.fn(),
    registerNotification: jest.fn(async () => ({
      registered: true,
      expires_at: new Date().toISOString(),
    })),
    unregisterNotification: jest.fn(async () => undefined),
  } as unknown as FakeApi;
  (globalThis as unknown as { __testApi: FakeApi }).__testApi = api;
  return api;
}

export function secureStore(): Map<string, string> {
  return (SecureStore as unknown as { __store: Map<string, string> }).__store;
}

export function notificationState(): {
  lastResponse: unknown;
  permission: 'granted' | 'denied' | 'undetermined';
  requestResult: 'granted' | 'denied';
  token: { type: string; data: string };
} {
  return (Notifications as unknown as { __state: ReturnType<typeof notificationState> }).__state;
}

export function bid(n: number): string {
  return `GEM/2026/B/${7000000 + n}`;
}

export function summary(n: number): TenderSummary {
  return {
    bid_number: bid(n),
    b_id: String(9000 + n),
    title: `RO plant 500 LPH supply ${n}`,
    category: 'Water purifier',
    quantity: n,
    ministry: 'Ministry of Jal Shakti',
    department: 'Department of Water Resources',
    end_at: '2030-01-15T09:30:00Z',
    is_open: true,
    read_status: 'not_read',
  };
}

export function candidate(n: number): SearchCandidate {
  const { is_open: _open, ...rest } = summary(n);
  return { ...rest, hybrid_score: 1 - n / 100 };
}

export function searchResponse(count: number, job: boolean) {
  return {
    catalog_version: 3,
    took_ms: 12,
    candidates: Array.from({ length: count }, (_, i) => candidate(i + 1)),
    analysis_job: job
      ? {
          job_id: '11111111-2222-4333-8444-555555555555',
          job_token: 'secret-job-token-abcdefghijklmnopqrstuvwxyz',
          status: 'processing' as const,
          batch_start: 1,
          batch_end: 10,
          max_candidates: 30,
        }
      : null,
  };
}

export const JOB_ID = '11111111-2222-4333-8444-555555555555';
export const JOB_TOKEN = 'secret-job-token-abcdefghijklmnopqrstuvwxyz';

export function jobState(
  status: AnalysisJob['status'],
  batchEnd: number,
  readyThrough: number,
): AnalysisJob {
  return {
    job_id: JOB_ID,
    status,
    batch_start: batchEnd - 9,
    batch_end: batchEnd,
    ready_count: readyThrough,
    processed_count: readyThrough,
    max_candidates: 30,
    total_candidates: 50,
    expires_at: '2030-01-01T00:00:00Z',
    candidates: Array.from({ length: batchEnd }, (_, i) => ({
      bid_number: bid(i + 1),
      search_position: i + 1,
      hybrid_score: 0.9,
      title: `RO plant 500 LPH supply ${i + 1}`,
      state: i < readyThrough ? 'ready' : i === readyThrough ? 'ocr' : 'queued',
      in_current_batch: i >= batchEnd - 10,
    })),
  };
}

export function recommendation(n: number, overrides: Partial<Recommendation> = {}): Recommendation {
  return {
    bid_number: bid(n),
    title: `RO plant 500 LPH supply ${n}`,
    fit_score: 90 - n,
    strong_match: true,
    headline: 'RO plant supply that matches your capability.',
    why: ['Matches RO plants', 'Delivery in Maharashtra'],
    blockers: [],
    cautions: [],
    evidence_ids: ['E3'],
    end_at: '2030-01-15T09:30:00Z',
    emd: {
      key: 'emd_amount',
      label: 'EMD amount',
      value: '50000',
      normalized: 50000,
      unit: 'INR',
      status: 'found',
      evidence_ids: ['E1'],
    },
    epbg: null,
    startup_relaxation: {
      key: 'startup_relaxation',
      label: 'Startup relaxation',
      value: 'Yes (Complete)',
      normalized: 'complete',
      status: 'found',
      evidence_ids: ['E2'],
    },
    mse_relaxation: null,
    warnings: [],
    ...overrides,
  };
}

export function best(status: RankingResponse['status'], recs: Recommendation[]): RankingResponse {
  return {
    status,
    recommendations: recs,
    ranking_method: 'ai',
    best_three: recs.slice(0, 3),
    processed_candidates: status === 'complete' ? 20 : 10,
    more_candidates_available: status === 'complete' ? true : null,
    next_batch_start: status === 'expanding' ? 11 : null,
    next_batch_end: status === 'expanding' ? 20 : null,
    retry_after_seconds: status === 'expanding' ? 2 : null,
  };
}

export function apiError(
  status: number,
  code: string,
  retryable = false,
  retryAfter: number | null = null,
) {
  return new ApiClientError(status, {
    code,
    message: code,
    retryable,
    retry_after_seconds: retryAfter,
  });
}

export async function storeJob(): Promise<void> {
  secureStore().set(
    `job.${JOB_ID}`,
    JSON.stringify({
      jobId: JOB_ID,
      token: JOB_TOKEN,
      query: 'RO plant',
      createdAt: new Date().toISOString(),
      expiresAt: null,
    }),
  );
  secureStore().set('jobs.v1', JSON.stringify([JOB_ID]));
}

export function resetDevice(): void {
  config.pushAvailable = true;
  secureStore().clear();
  const n = notificationState();
  n.lastResponse = null;
  n.permission = 'undetermined';
  n.requestResult = 'granted';
}
