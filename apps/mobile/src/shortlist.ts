import * as Crypto from 'expo-crypto';
import { ApiClientError, type Api } from '@onbusiness/api-client';
import { listJobs, saveJob, type StoredJob } from './storage';

// Only an explicit seller action starts a billable read. Opening a URL by itself must never do so.
// The form and its submit handler share the request, even after a lost response or a double tap.
interface Attempt {
  api: Api;
  query: string;
  catalogVersion?: number;
  key: string;
  started: number;
  promise?: Promise<StoredJob>;
}
const attempts = new Map<string, Attempt>();
const lifetime = 24 * 3600 * 1000;

export function clearShortlists() {
  attempts.clear();
}

export function finishShortlist(query: string) {
  attempts.delete(query);
}

async function begin(attempt: Attempt): Promise<StoredJob> {
  const { query, api, key } = attempt;
  const stillCurrent = () => attempts.get(query) === attempt;
  const existing = await findDraft(query, attempt.catalogVersion);
  if (!stillCurrent()) throw new Error('Analysis cleared');
  if (existing) return existing;
  const response = await api.search({ query, limit: 50, start_analysis: true }, key);
  const job = response.analysis_job;
  if (!job) throw new ApiClientError(404, { code: 'no_candidates', retryable: false });
  if (!stillCurrent()) throw new Error('Analysis cleared');
  const stored: StoredJob = {
    jobId: job.job_id,
    token: job.job_token,
    query,
    catalogVersion: response.catalog_version,
    awaitingPreferences: true,
    createdAt: new Date(attempt.started).toISOString(),
    expiresAt: new Date(attempt.started + lifetime).toISOString(),
  };
  await saveJob(stored);
  if (!stillCurrent()) throw new Error('Analysis cleared');
  return stored;
}

async function findDraft(query: string, catalogVersion?: number) {
  return (await listJobs()).find(
    (job) =>
      job.awaitingPreferences &&
      job.query === query &&
      // Resume links intentionally keep their original draft. A fresh shortlist
      // started from the results page must cover at least that publication.
      (catalogVersion === undefined || (job.catalogVersion ?? -1) >= catalogVersion) &&
      job.expiresAt &&
      Date.parse(job.expiresAt) > Date.now(),
  );
}

export function prepareShortlist(
  api: Api,
  query: string,
  catalogVersion?: number,
): Promise<StoredJob> {
  const now = Date.now();
  for (const [id, attempt] of attempts) {
    if (attempt.api !== api || now - attempt.started >= lifetime) attempts.delete(id);
  }
  const attempt: Attempt = attempts.get(query) ?? {
    api,
    query,
    catalogVersion,
    key: Crypto.randomUUID(),
    started: now,
  };
  attempts.set(query, attempt);
  if (!attempt.promise) {
    attempt.promise = begin(attempt)
      .then((job) => {
        // A resolved draft is owned by SecureStore. Re-read it on submit so
        // deleted, evicted and expired jobs cannot come back from this Map.
        if (attempts.get(query) === attempt) attempts.delete(query);
        return job;
      })
      .catch((error: unknown) => {
        attempt.promise = undefined;
        if (
          error instanceof ApiClientError &&
          error.status > 0 &&
          error.status < 500 &&
          error.code !== 'idempotency_in_progress' &&
          attempts.get(query) === attempt
        )
          attempts.delete(query);
        throw error;
      });
  }
  return attempt.promise;
}

// The form only observes a read already requested by tapping the shortlist action.
export function pendingShortlist(api: Api, query: string, catalogVersion?: number) {
  if (!query) return undefined;
  const pending = attempts.get(query);
  return (pending?.api === api ? pending.promise : undefined) ?? findDraft(query, catalogVersion);
}
