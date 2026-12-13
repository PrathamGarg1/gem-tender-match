import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState, type AppStateStatus } from 'react-native';
import {
  ApiClientError,
  type AnalysisJob,
  type Api,
  type BestThreeResponse,
  type SellerPreferences,
} from '@onbusiness/api-client';
import { friendlyError, type LocalSellerPreferences } from '@onbusiness/shared-types';
import { registerForJobNotifications } from './notifications';
import { forgetJob, loadJob, loadPreferences, type StoredJob } from './storage';

export const POLL_MS = 2000;
const MAX_BACKOFF_MS = 30000;

export type AnalysisPhase =
  'loading' | 'token_missing' | 'processing' | 'ranking' | 'complete' | 'expired' | 'error';

export interface AnalysisError {
  code: string;
  message: string;
  retryable: boolean;
}

export interface AnalysisState {
  phase: AnalysisPhase;
  job: AnalysisJob | null;
  best: BestThreeResponse | null;
  error: AnalysisError | null;
  offline: boolean;
  query: string | null;
}

/** Recommendations are cached in memory only for this app session. */
const bestCache = new Map<string, BestThreeResponse>();

export function clearCachedRecommendations(): void {
  bestCache.clear();
}

export function toRankPreferences(prefs: LocalSellerPreferences): SellerPreferences {
  return {
    service_states: prefs.service_states,
    capabilities: prefs.capabilities.trim(),
    max_emd_inr: prefs.max_emd_inr,
    dpiit_startup: prefs.dpiit_startup,
    mse: prefs.mse,
    turnover_lakh: prefs.turnover_lakh,
    experience_years: prefs.experience_years,
  };
}

function asError(error: unknown): ApiClientError {
  if (error instanceof ApiClientError) return error;
  return new ApiClientError(0, { code: 'network_error', retryable: true });
}

export function useAnalysis(api: Api, jobId: string): AnalysisState & { retry: () => void } {
  const [state, setState] = useState<AnalysisState>(() => {
    const cached = bestCache.get(jobId);
    return {
      phase: cached ? 'complete' : 'loading',
      job: null,
      best: cached ?? null,
      error: null,
      offline: false,
      query: null,
    };
  });
  const stored = useRef<StoredJob | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const active = useRef(true);
  const stopped = useRef(Boolean(bestCache.get(jobId)));
  const rankedFor = useRef<number | null>(null);
  const failures = useRef(0);
  const inFlight = useRef(false);

  const schedule = useCallback((delay: number, fn: () => void) => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(fn, delay);
  }, []);

  const rank = useCallback(
    async (job: AnalysisJob): Promise<number | null> => {
      const token = stored.current?.token;
      if (!token) return null;
      rankedFor.current = job.batch_end;
      setState((s) => ({ ...s, phase: 'ranking', job }));
      const prefs = toRankPreferences(await loadPreferences());
      try {
        const result = await api.rank(jobId, token, prefs);
        if (result.status === 'complete') {
          bestCache.set(jobId, result);
          stopped.current = true;
          setState((s) => ({ ...s, phase: 'complete', best: result, error: null }));
          return null;
        }
        setState((s) => ({ ...s, phase: 'processing', best: result, error: null }));
        void registerForJobNotifications(api, jobId, token, { prompt: false });
        return (result.retry_after_seconds ?? 2) * 1000;
      } catch (e) {
        const err = asError(e);
        rankedFor.current = null;
        if (err.code === 'batch_not_ready') return (err.retryAfterSeconds ?? 2) * 1000;
        throw err;
      }
    },
    [api, jobId],
  );

  const tick = useCallback(async () => {
    if (stopped.current || !active.current || inFlight.current) return;
    const token = stored.current?.token;
    if (!token) return;
    inFlight.current = true;
    let next = POLL_MS;
    try {
      const job = await api.job(jobId, token);
      failures.current = 0;
      setState((s) => ({
        ...s,
        job,
        offline: false,
        error: null,
        phase: s.phase === 'ranking' ? s.phase : 'processing',
      }));
      const ready = job.status === 'batch_ready' || job.status === 'complete';
      if (ready && rankedFor.current !== job.batch_end) {
        const after = await rank(job);
        if (after === null) return;
        next = after;
      }
    } catch (e) {
      const err = asError(e);
      if (err.status === 410) {
        stopped.current = true;
        await forgetJob(jobId);
        setState((s) => ({ ...s, phase: 'expired', error: describe(err) }));
        return;
      }
      if (err.status === 404) {
        stopped.current = true;
        setState((s) => ({ ...s, phase: 'token_missing', error: describe(err) }));
        return;
      }
      if (err.status === 0) {
        failures.current += 1;
        next = Math.min(POLL_MS * 2 ** failures.current, MAX_BACKOFF_MS);
        setState((s) => ({ ...s, offline: true }));
      } else if (err.retryable) {
        failures.current += 1;
        next = Math.max((err.retryAfterSeconds ?? 0) * 1000, POLL_MS * 2 ** failures.current);
        next = Math.min(next, MAX_BACKOFF_MS * 4);
        setState((s) => ({ ...s, phase: 'error', error: describe(err) }));
      } else {
        stopped.current = true;
        setState((s) => ({ ...s, phase: 'error', error: describe(err) }));
        return;
      }
    } finally {
      inFlight.current = false;
    }
    if (!stopped.current && active.current) schedule(next, () => void tick());
  }, [api, jobId, rank, schedule]);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const job = await loadJob(jobId);
      if (cancelled) return;
      stored.current = job;
      if (!job) {
        stopped.current = true;
        setState((s) => ({
          ...s,
          phase: 'token_missing',
          error: describe(new ApiClientError(404, { code: 'job_not_found' })),
        }));
        return;
      }
      setState((s) => ({ ...s, query: job.query }));
      if (!stopped.current) void tick();
    })();
    const onAppState = (next: AppStateStatus) => {
      const nowActive = next === 'active';
      if (nowActive && !active.current) {
        active.current = true;
        if (!stopped.current) void tick();
      } else if (!nowActive) {
        active.current = false;
        if (timer.current) clearTimeout(timer.current);
      }
    };
    const sub = AppState.addEventListener('change', onAppState);
    return () => {
      cancelled = true;
      stopped.current = true;
      sub.remove();
      if (timer.current) clearTimeout(timer.current);
    };
  }, [jobId, tick]);

  const retry = useCallback(() => {
    if (state.phase === 'expired' || state.phase === 'token_missing') return;
    stopped.current = false;
    failures.current = 0;
    rankedFor.current = null;
    setState((s) => ({ ...s, phase: 'processing', error: null }));
    void tick();
  }, [state.phase, tick]);

  return { ...state, retry };
}

function describe(err: ApiClientError): AnalysisError {
  return { code: err.code, message: friendlyError(err.code), retryable: err.retryable };
}
