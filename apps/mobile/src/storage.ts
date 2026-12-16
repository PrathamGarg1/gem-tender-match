import { advanceOffer, OFFER_KEY, type OfferState } from './offer';
import * as SecureStore from './secureStore';
import { EMPTY_PREFERENCES, type LocalSellerPreferences } from '@onbusiness/shared-types';

/** Only the rank request may send a job's saved answers off the device. */
const SUPPLIES_KEY = 'seller.supplies.v1';
const PREFS_KEY = 'prefs.v1';
const RECENT_KEY = 'recent.v1';
const JOB_INDEX_KEY = 'jobs.v1';
const PUSH_KEY = 'push.v1';
const PUSH_PREFERENCE_KEY = 'push.preference.v1';
const MAX_RECENT = 8;
const MAX_RECENT_BYTES = 1800;
export const MAX_JOBS = 5;

const OPTIONS: SecureStore.SecureStoreOptions = {
  keychainAccessible: SecureStore.AFTER_FIRST_UNLOCK_THIS_DEVICE_ONLY,
};

export interface StoredJob {
  jobId: string;
  token: string;
  query: string;
  catalogVersion?: number;
  createdAt: string;
  expiresAt: string | null;
  preferences?: LocalSellerPreferences;
  awaitingPreferences?: boolean;
  /** Only jobs confirmed on the form that discloses search use in ranking. */
  includeSearchIntent?: boolean;
  notificationsDisabled?: boolean;
  notificationStatus?: 'pending' | 'registered' | 'failed' | 'denied' | 'finished';
}

export interface StoredPush {
  /** Never store the native device token. */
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

// Keep read-modify-write cycles, such as concurrent saves or deleting the device data,
// in order. Never wait on the network inside this queue.
let pendingWrite = Promise.resolve();
function update<T>(operation: () => Promise<T>): Promise<T> {
  const task = pendingWrite.then(operation);
  pendingWrite = task.then(
    () => undefined,
    () => undefined,
  );
  return task;
}

// A missing list means this is the first visit. An empty list is a deliberate skip.
// Keep individual writes small, including when a supplier adds long Unicode names.
export async function loadSupplies(): Promise<string[] | null> {
  const count = await readJson<number>(SUPPLIES_KEY);
  if (count === null) return null;
  const names = await Promise.all(
    Array.from({ length: count }, (_, i) => readJson<string>(SUPPLIES_KEY + '.' + i)),
  );
  return names.filter(
    (n): n is string => typeof n === 'string' && n.length >= 2 && n.length <= 200,
  );
}

async function writeSupplies(names: string[]) {
  const before = (await readJson<number>(SUPPLIES_KEY)) ?? 0;
  for (const [index, name] of names.entries()) await writeJson(SUPPLIES_KEY + '.' + index, name);
  await writeJson(SUPPLIES_KEY, names.length);
  for (let index = names.length; index < before; index++)
    await SecureStore.deleteItemAsync(SUPPLIES_KEY + '.' + index, OPTIONS);
}
export function saveSupplies(names: string[], profile?: LocalSellerPreferences) {
  return update(async () => {
    if (profile) await writeJson(PREFS_KEY, profile);
    await writeSupplies(names);
  });
}

export async function loadPreferences(): Promise<LocalSellerPreferences> {
  const stored = await readJson<Partial<LocalSellerPreferences>>(PREFS_KEY);
  return { ...EMPTY_PREFERENCES, ...(stored ?? {}) };
}

export function savePreferences(prefs: LocalSellerPreferences): Promise<void> {
  return update(() => writeJson(PREFS_KEY, prefs));
}

export async function hasSavedPreferences(): Promise<boolean> {
  return (await SecureStore.getItemAsync(PREFS_KEY, OPTIONS)) !== null;
}

export async function loadRecentSearches(): Promise<string[]> {
  return (await readJson<string[]>(RECENT_KEY)) ?? [];
}

export function addRecentSearch(query: string): Promise<string[]> {
  return update(async () => {
    const q = query.trim();
    const current = await loadRecentSearches();
    if (!q) return current;
    const next = [q, ...current.filter((item) => item.toLowerCase() !== q.toLowerCase())].slice(
      0,
      MAX_RECENT,
    );
    // SecureStore limits bytes. A Hindi query may need three per character.
    const size = () => encodeURIComponent(JSON.stringify(next)).replace(/%../g, 'x').length;
    while (next.length > 1 && size() > MAX_RECENT_BYTES) next.pop();
    await writeJson(RECENT_KEY, next);
    return next;
  });
}

export function clearRecentSearches(): Promise<void> {
  return update(() => SecureStore.deleteItemAsync(RECENT_KEY, OPTIONS));
}

async function jobIds(): Promise<string[]> {
  return (await readJson<string[]>(JOB_INDEX_KEY)) ?? [];
}

async function removeRecord(jobId: string): Promise<void> {
  await SecureStore.deleteItemAsync(`job.${jobId}`, OPTIONS);
  await SecureStore.deleteItemAsync(`answers.${jobId}`, OPTIONS);
  const push = await loadPushRegistration();
  if (push?.jobIds.includes(jobId)) {
    await writePush({ ...push, jobIds: push.jobIds.filter((id) => id !== jobId) });
  }
}

export function saveJob(job: StoredJob): Promise<void> {
  return update(async () => {
    const { jobId, preferences, ...metadata } = job;
    const index = [jobId, ...(await jobIds()).filter((id) => id !== jobId)];
    for (const stale of index.splice(MAX_JOBS)) await removeRecord(stale);
    await writeJson(JOB_INDEX_KEY, index);
    // Split long multilingual answers and query text across two secure items.
    if (preferences) await writeJson(`answers.${jobId}`, preferences);
    await writeJson(`job.${jobId}`, { jobId, ...metadata });
  });
}

export async function loadJob(jobId: string): Promise<StoredJob | null> {
  if (!/^[A-Za-z0-9-]{8,64}$/.test(jobId)) return null;
  const job = await readJson<StoredJob>(`job.${jobId}`);
  if (job?.jobId !== jobId || !job.token) return null;
  const preferences = await readJson<LocalSellerPreferences>(`answers.${jobId}`);
  return preferences ? { ...job, preferences } : job;
}

export function updateJob(
  jobId: string,
  token: string,
  patch: Partial<Pick<StoredJob, 'expiresAt' | 'notificationsDisabled' | 'notificationStatus'>>,
): Promise<void> {
  return update(async () => {
    const job = await readJson<StoredJob>(`job.${jobId}`);
    if (job?.token === token) await writeJson(`job.${jobId}`, { ...job, ...patch });
  });
}

export async function latestJob(): Promise<StoredJob | null> {
  let latest: StoredJob | null = null;
  for (const job of await listJobs()) {
    if (job.expiresAt && Date.parse(job.expiresAt) <= Date.now()) {
      await forgetJob(job.jobId, job.token);
    } else {
      latest ??= job;
    }
  }
  return latest;
}

export function forgetJob(jobId: string, token?: string): Promise<void> {
  return update(async () => {
    // An idempotent retry may already have rotated the token.
    if (token && (await loadJob(jobId))?.token !== token) return;
    const index = (await jobIds()).filter((id) => id !== jobId);
    await removeRecord(jobId);
    await writeJson(JOB_INDEX_KEY, index);
  });
}

export async function listJobs(): Promise<StoredJob[]> {
  const jobs: StoredJob[] = [];
  for (const id of await jobIds()) {
    const job = await loadJob(id);
    if (job) jobs.push(job);
  }
  return jobs;
}

export async function loadPushRegistration(): Promise<StoredPush | null> {
  return readJson<StoredPush>(PUSH_KEY);
}

export async function loadPushPreference(): Promise<boolean | null> {
  const preference = await readJson<boolean>(PUSH_PREFERENCE_KEY);
  return typeof preference === 'boolean' ? preference : null;
}

export function savePushPreference(enabled: boolean): Promise<void> {
  return update(() => writeJson(PUSH_PREFERENCE_KEY, enabled));
}

async function writePush(push: StoredPush): Promise<void> {
  if (push.jobIds.length) await writeJson(PUSH_KEY, push);
  else await SecureStore.deleteItemAsync(PUSH_KEY, OPTIONS);
}

export function savePushRegistration(push: StoredPush): Promise<void> {
  return update(() => writePush(push));
}

/** Delete every on-device search, preference, job token, answer snapshot and push record. */
export function deleteAllLocalData(): Promise<void> {
  return update(async () => {
    for (const id of await jobIds()) await removeRecord(id);
    await writeSupplies([]);
    await clearBookmarks();
    for (const key of [
      SUPPLIES_KEY,
      PREFS_KEY,
      RECENT_KEY,
      JOB_INDEX_KEY,
      PUSH_KEY,
      PUSH_PREFERENCE_KEY,
      OFFER_KEY,
    ]) {
      await SecureStore.deleteItemAsync(key, OPTIONS);
    }
  });
}

// Store only a capped count and deadline. This never grants a purchase entitlement.
export function offerDeadline(countSearch: boolean) {
  return update(async () => {
    const previous = await readJson<OfferState>(OFFER_KEY);
    const next = advanceOffer(previous, countSearch, Date.now());
    if (countSearch && next !== previous) await writeJson(OFFER_KEY, next);
    return next.endsAt;
  });
}

const SAVED_KEY = 'saved.bids.v1';
export type BookmarkData = { bid_number: string; title: string; end_at: string | null };
export async function bookmarked() {
  const size = (await readJson<number>(SAVED_KEY)) ?? 0;
  const chunks = await Promise.all(
    Array.from({ length: size }, (_, i) => readJson<BookmarkData>(SAVED_KEY + '.' + i)),
  );
  return chunks.filter((x): x is BookmarkData => x !== null);
}
async function clearBookmarks() {
  const size = (await readJson<number>(SAVED_KEY)) ?? 0;
  for (let i = 0; i < size; i++) await SecureStore.deleteItemAsync(SAVED_KEY + '.' + i, OPTIONS);
  await SecureStore.deleteItemAsync(SAVED_KEY, OPTIONS);
}
export function toggleBookmark(item: BookmarkData) {
  return update(async () => {
    const items = await bookmarked();
    const index = items.findIndex((b) => b.bid_number === item.bid_number);
    if (index < 0) {
      await writeJson(SAVED_KEY + '.' + items.length, {
        bid_number: item.bid_number,
        title: Array.from(item.title).slice(0, 240).join(''),
        end_at: item.end_at,
      });
      await writeJson(SAVED_KEY, items.length + 1);
      return true;
    }
    const last = items.length - 1;
    if (index !== last) await writeJson(SAVED_KEY + '.' + index, items[last]);
    await writeJson(SAVED_KEY, last);
    await SecureStore.deleteItemAsync(SAVED_KEY + '.' + last, OPTIONS);
    return false;
  });
}
