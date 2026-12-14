import { act, renderHook, waitFor } from '@testing-library/react-native';
import { EMPTY_PREFERENCES } from '@onbusiness/shared-types';
import { clearCachedRecommendations, useAnalysis } from '../src/analysis';
import { registerForJobNotifications, revokeJobNotifications } from '../src/notifications';
import {
  MAX_JOBS,
  addRecentSearch,
  deleteAllLocalData,
  forgetJob,
  latestJob,
  listJobs,
  loadJob,
  loadPushRegistration,
  loadRecentSearches,
  saveJob,
  savePreferences,
  type StoredJob,
} from '../src/storage';
import {
  JOB_ID,
  JOB_TOKEN,
  apiError,
  best,
  installApi,
  jobState,
  notificationState,
  recommendation,
  resetDevice,
  secureStore,
} from './helpers';

const answers = { ...EMPTY_PREFERENCES, max_emd_inr: 25000, capabilities: 'RO plants' };

function makeJob(patch: Partial<StoredJob> = {}): StoredJob {
  return {
    jobId: JOB_ID,
    token: JOB_TOKEN,
    preferences: answers,
    query: 'RO',
    createdAt: new Date().toISOString(),
    expiresAt: null,
    ...patch,
  };
}

beforeEach(() => {
  resetDevice();
  clearCachedRecommendations();
});

describe('analysis lifecycle', () => {
  it('resumes with the original answers and restores the entire finished analysis from memory', async () => {
    const api = installApi();
    await saveJob(makeJob());
    await savePreferences({ ...answers, capabilities: 'UPS', max_emd_inr: 999999 });
    const ready = jobState('batch_ready', 50, 50);
    api.job.mockResolvedValue(ready);
    const ranked = best(
      'complete',
      [1, 2, 3, 4, 5].map((n) => recommendation(n)),
    );
    api.rank.mockResolvedValue(ranked);

    const first = await renderHook(() => useAnalysis(api, JOB_ID));
    await waitFor(() => expect(first.result.current.phase).toBe('complete'));
    expect(api.rank).toHaveBeenCalledWith(JOB_ID, JOB_TOKEN, answers);
    expect((await latestJob())?.expiresAt).toEqual(ready.expires_at);
    await first.unmount();

    const reopened = await renderHook(() => useAnalysis(api, JOB_ID));
    await waitFor(() => expect(reopened.result.current.phase).toBe('complete'));
    expect(reopened.result.current.job?.candidates).toHaveLength(50);
    expect(reopened.result.current.best).toEqual(ranked);
    expect(api.rank).toHaveBeenCalledTimes(1);
    await reopened.unmount();

    await forgetJob(JOB_ID);
    const missing = await renderHook(() => useAnalysis(api, JOB_ID));
    await waitFor(() => expect(missing.result.current.phase).toBe('token_missing'));
    expect(missing.result.current.best).toBeNull();
    expect(api.job).toHaveBeenCalledTimes(2);
  });

  it('removes closed, expired and revised bids when reopening without a second rank', async () => {
    const api = installApi();
    await saveJob(makeJob());
    const ready = jobState('batch_ready', 10, 10);
    ready.candidates[0]!.listing_revision = 'before';
    api.job.mockResolvedValueOnce(ready);
    api.rank.mockResolvedValue(
      best('complete', [
        recommendation(1),
        recommendation(2),
        recommendation(3, { end_at: '2020-01-01T00:00:00Z' }),
        recommendation(4),
      ]),
    );
    const first = await renderHook(() => useAnalysis(api, JOB_ID));
    await waitFor(() => expect(first.result.current.phase).toBe('complete'));
    expect(first.result.current.best?.recommendations).toHaveLength(3);
    await first.unmount();
    const updated = jobState('complete', 10, 10);
    updated.candidates[0]!.listing_revision = 'after';
    updated.candidates[1]!.is_open = false;
    api.job.mockResolvedValue(updated);
    const second = await renderHook(() => useAnalysis(api, JOB_ID));
    await waitFor(() => expect(second.result.current.phase).toBe('complete'));
    expect(second.result.current.best?.recommendations).toEqual([recommendation(4)]);
    expect(second.result.current.shortlistChanged).toBe(true);
    expect(api.rank).toHaveBeenCalledTimes(1);
  });

  it('ignores a late response when a notification switches to a different job', async () => {
    const api = installApi();
    const nextId = 'job-two-12345';
    await saveJob(makeJob());
    await saveJob(makeJob({ jobId: nextId, token: 'second-token', query: 'UPS' }));
    let resolve!: (response: ReturnType<typeof best>) => void;
    api.job.mockResolvedValueOnce(jobState('batch_ready', 50, 50)).mockResolvedValue({
      ...jobState('processing', 50, 1),
      job_id: nextId,
    });
    api.rank.mockImplementation(
      () =>
        new Promise((done) => {
          resolve = done;
        }),
    );
    const screen = await renderHook((id: string) => useAnalysis(api, id), { initialProps: JOB_ID });
    await waitFor(() => expect(screen.result.current.phase).toBe('ranking'));
    await screen.rerender(nextId);
    await waitFor(() => expect(screen.result.current.query).toBe('UPS'));
    await act(async () => resolve(best('complete', [recommendation(1)])));
    expect(api.job).toHaveBeenLastCalledWith(nextId, 'second-token');
    expect(screen.result.current.best).toBeNull();
    expect(screen.result.current.job?.job_id).toBe(nextId);
  });

  it('discards pending results after local deletion and never restores a deleted token', async () => {
    const api = installApi();
    await saveJob(makeJob());
    let resolve!: (response: ReturnType<typeof jobState>) => void;
    api.job.mockImplementation(
      () =>
        new Promise((done) => {
          resolve = done;
        }),
    );
    const screen = await renderHook(() => useAnalysis(api, JOB_ID));
    await waitFor(() => expect(api.job).toHaveBeenCalled());
    await act(async () => {
      await deleteAllLocalData();
      clearCachedRecommendations();
      resolve(jobState('batch_ready', 50, 50));
    });
    expect(screen.result.current.phase).toBe('token_missing');
    expect(api.rank).not.toHaveBeenCalled();
    expect(secureStore().size).toBe(0);
  });

  it('forgets expired or unavailable jobs instead of offering them on home', async () => {
    const api = installApi();
    await saveJob(makeJob({ expiresAt: new Date(Date.now() - 10000).toISOString() }));
    const expired = await renderHook(() => useAnalysis(api, JOB_ID));
    await waitFor(() => expect(expired.result.current.phase).toBe('expired'));
    expect(api.job).not.toHaveBeenCalled();
    expect(await latestJob()).toBeNull();
    expect(secureStore().has(`answers.${JOB_ID}`)).toBe(false);
    await expired.unmount();
    await saveJob(makeJob());
    api.job.mockRejectedValue(apiError(404, 'job_not_found'));
    const missing = await renderHook(() => useAnalysis(api, JOB_ID));
    await waitFor(() => expect(missing.result.current.phase).toBe('token_missing'));
    expect(await latestJob()).toBeNull();
  });
});

describe('device updates', () => {
  it('keeps simultaneous saves ordered and evicts old answers along with their tokens', async () => {
    await Promise.all(
      Array.from({ length: MAX_JOBS + 1 }, (_, n) => saveJob(makeJob({ jobId: `analysis-${n}` }))),
    );
    expect(await listJobs()).toHaveLength(MAX_JOBS);
    expect(secureStore().has('answers.analysis-0')).toBe(false);
    expect(await loadJob('analysis-0')).toBeNull();
    await saveJob(makeJob());
    await saveJob(makeJob({ token: 'rotated' }));
    await forgetJob(JOB_ID, JOB_TOKEN);
    expect((await loadJob(JOB_ID))?.token).toBe('rotated');
    await deleteAllLocalData();
    expect(secureStore().size).toBe(0);
  });

  it('preserves recent searches in order and respects UTF-8 storage limits', async () => {
    await Promise.all(['RO', 'UPS', 'ro', 'Pipes'].map(addRecentSearch));
    expect(await loadRecentSearches()).toEqual(['Pipes', 'ro', 'UPS']);
    await Promise.all(['क', 'ख', 'ग', 'घ'].map((letter) => addRecentSearch(letter.repeat(200))));
    expect(Buffer.byteLength(secureStore().get('recent.v1')!)).toBeLessThanOrEqual(1800);
    expect((await loadRecentSearches())[0]).toBe('घ'.repeat(200));
  });

  it('retains failed push revocations for retry and honours opt-out when a job expands', async () => {
    const api = installApi();
    await saveJob(makeJob());
    notificationState().permission = 'granted';
    const register = () => registerForJobNotifications(api, JOB_ID, JOB_TOKEN, { prompt: false });
    expect(await register()).toBe('registered');
    api.unregisterNotification.mockRejectedValueOnce(apiError(0, 'network_error', true));
    expect(await revokeJobNotifications(api)).toBe(false);
    expect((await loadPushRegistration())?.jobIds).toEqual([JOB_ID]);
    expect(await revokeJobNotifications(api)).toBe(true);
    expect(await loadPushRegistration()).toBeNull();
    expect(await register()).toBe('denied');
    expect(api.registerNotification).toHaveBeenCalledTimes(1);
    expect(api.unregisterNotification).toHaveBeenCalledTimes(2);
  });
});
