import * as SecureStore from 'expo-secure-store';
import { EMPTY_PREFERENCES, type LocalSellerPreferences } from '@onbusiness/shared-types';

/**
 * Everything the app remembers lives here, on the device, in SecureStore.
 * Nothing in this module is sent anywhere; callers decide what to send.
 */

const PREFS_KEY = 'prefs.v1';
const RECENT_KEY = 'recent.v1';
const JOB_INDEX_KEY = 'jobs.v1';
const PUSH_KEY = 'push.v1';
const MAX_RECENT = 8;
const MAX_RECENT_BYTES = 1800;
const MAX_JOBS = 5;

const OPTIONS: SecureStore.SecureStoreOptions = {
  keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY,
};

export interface StoredJob {
  jobId: string;
  token: string;
  query: string;
  createdAt: string;
  expiresAt: string | null;
}

export interface StoredPush {
  /** Jobs registered for a ready notification; the device token itself is never stored here. */
  jobIds: string[];
  platform: 'android' | 'ios' | 'ios_sandbox';
  registeredAt: string;
}

async function readJson<T>(key: string): Promise<T | null> {
  const raw = await SecureStore.getItemAsync(key, OPTIONS);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as T;
  } catch {
    await SecureStore.deleteItemAsync(key, OPTIONS);
    return null;
  }
}

async function writeJson(key: string, value: unknown): Promise<void> {
  await SecureStore.setItemAsync(key, JSON.stringify(value), OPTIONS);
}

function jobKey(jobId: string): string {
  return `job.${jobId.replace(/[^A-Za-z0-9._-]/g, '_')}`;
}

export async function loadPreferences(): Promise<LocalSellerPreferences> {
  const stored = await readJson<Partial<LocalSellerPreferences>>(PREFS_KEY);
  return { ...EMPTY_PREFERENCES, ...(stored ?? {}) };
}

export async function savePreferences(prefs: LocalSellerPreferences): Promise<void> {
  await writeJson(PREFS_KEY, prefs);
}

export async function hasSavedPreferences(): Promise<boolean> {
  return (await SecureStore.getItemAsync(PREFS_KEY, OPTIONS)) !== null;
}

export async function loadRecentSearches(): Promise<string[]> {
  return (await readJson<string[]>(RECENT_KEY)) ?? [];
}

export async function addRecentSearch(query: string): Promise<string[]> {
  const q = query.trim();
  if (!q) return loadRecentSearches();
  const current = await loadRecentSearches();
  const next = [q, ...current.filter((item) => item.toLowerCase() !== q.toLowerCase())].slice(
    0,
    MAX_RECENT,
  );
  while (next.length > 1 && JSON.stringify(next).length > MAX_RECENT_BYTES) next.pop();
  await writeJson(RECENT_KEY, next);
  return next;
}

export async function clearRecentSearches(): Promise<void> {
  await SecureStore.deleteItemAsync(RECENT_KEY, OPTIONS);
}

export async function saveJob(job: StoredJob): Promise<void> {
  const index = ((await readJson<string[]>(JOB_INDEX_KEY)) ?? []).filter((id) => id !== job.jobId);
  index.unshift(job.jobId);
  for (const stale of index.splice(MAX_JOBS)) {
    await SecureStore.deleteItemAsync(jobKey(stale), OPTIONS);
  }
  await writeJson(jobKey(job.jobId), job);
  await writeJson(JOB_INDEX_KEY, index);
}

export async function loadJob(jobId: string): Promise<StoredJob | null> {
  return readJson<StoredJob>(jobKey(jobId));
}

export async function latestJob(): Promise<StoredJob | null> {
  const index = (await readJson<string[]>(JOB_INDEX_KEY)) ?? [];
  for (const id of index) {
    const job = await loadJob(id);
    if (job && (!job.expiresAt || Date.parse(job.expiresAt) > Date.now())) return job;
  }
  return null;
}

export async function forgetJob(jobId: string): Promise<void> {
  const index = ((await readJson<string[]>(JOB_INDEX_KEY)) ?? []).filter((id) => id !== jobId);
  await SecureStore.deleteItemAsync(jobKey(jobId), OPTIONS);
  await writeJson(JOB_INDEX_KEY, index);
}

export async function listJobs(): Promise<StoredJob[]> {
  const index = (await readJson<string[]>(JOB_INDEX_KEY)) ?? [];
  const jobs: StoredJob[] = [];
  for (const id of index) {
    const job = await loadJob(id);
    if (job) jobs.push(job);
  }
  return jobs;
}

export async function loadPushRegistration(): Promise<StoredPush | null> {
  return readJson<StoredPush>(PUSH_KEY);
}

export async function savePushRegistration(push: StoredPush): Promise<void> {
  await writeJson(PUSH_KEY, push);
}

export async function clearPushRegistration(): Promise<void> {
  await SecureStore.deleteItemAsync(PUSH_KEY, OPTIONS);
}

/** Delete every on-device search, preference, job token and push record. */
export async function deleteAllLocalData(): Promise<void> {
  const index = (await readJson<string[]>(JOB_INDEX_KEY)) ?? [];
  for (const id of index) await SecureStore.deleteItemAsync(jobKey(id), OPTIONS);
  for (const key of [PREFS_KEY, RECENT_KEY, JOB_INDEX_KEY, PUSH_KEY]) {
    await SecureStore.deleteItemAsync(key, OPTIONS);
  }
}
