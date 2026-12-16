import { useCallback, useEffect, useState } from 'react';
import { AppState, type AppStateStatus } from 'react-native';
import {
  ApiClientError,
  type AnalysisJob,
  type Api,
  type SellerPreferences,
} from '@onbusiness/api-client';
import { friendlyError, type LocalSellerPreferences } from '@onbusiness/shared-types';
import { registerForJobNotifications } from './notifications';
import {
  MAX_JOBS,
  forgetJob,
  loadJob,
  loadPreferences,
  updateJob,
  type StoredJob,
} from './storage';

export const POLL_MS = 2000;
const MAX_BACKOFF_MS = 30000;

export type AnalysisPhase =
  | 'loading'
  | 'preferences'
  | 'token_missing'
  | 'processing'
  | 'ranking'
  | 'complete'
  | 'expired'
  | 'error';

export interface AnalysisError {
  code: string;
  message: string;
  retryable: boolean;
}

type Ranking = Awaited<ReturnType<Api['rank']>>;

export interface AnalysisState {
  phase: AnalysisPhase;
  job: AnalysisJob | null;
  best: Ranking | null;
  error: AnalysisError | null;
  offline: boolean;
  shortlistChanged: boolean;
  query: string | null;
}

const INITIAL: AnalysisState = {
  phase: 'loading',
  job: null,
  best: null,
  error: null,
  offline: false,
  shortlistChanged: false,
  query: null,
};

// Keep the candidate list with the recommendations so reopening an analysis restores
// the entire screen. Never display this cache before checking the phone's job and expiry.
interface CompletedAnalysis {
  createdAt: string;
  job: AnalysisJob;
  best: Ranking;
  changed?: boolean;
}
const bestCache = new Map<string, CompletedAnalysis>();
const onClear = new Set<() => void>();

export function clearCachedRecommendations(): void {
  bestCache.clear();
  for (const clear of onClear) clear();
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

export function useAnalysis(api: Api, jobId: string): AnalysisState & { retry: () => void } {
  const [state, setState] = useState({ ...INITIAL, jobId });
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt((n) => n + 1), []);

  useEffect(() => {
    // The router can reuse this screen for a different notification. Timers, requests
    // and completion flags must belong to only one job and one attempt.
    let cancelled = false;
    let active = AppState.currentState !== 'background' && AppState.currentState !== 'inactive';
    let busy = false;
    let complete = false;
    let failures = 0;
    let expandedThrough = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let expiry: ReturnType<typeof setTimeout> | undefined;
    let stored: StoredJob | null = null;
    setState({ ...INITIAL, jobId });

    function patch(change: Partial<AnalysisState>) {
      if (!cancelled) setState((current) => ({ ...current, ...change }));
    }

    function stop() {
      cancelled = true;
      clearTimeout(timer);
      clearTimeout(expiry);
    }

    function unavailable(expired: boolean) {
      if (cancelled) return;
      bestCache.delete(jobId);
      const code = expired ? 'job_expired' : 'job_not_found';
      setState({
        ...INITIAL,
        jobId,
        phase: expired ? 'expired' : 'token_missing',
        query: expired ? (stored?.query ?? null) : null,
        error: { code, message: friendlyError(code), retryable: false },
      });
      stop();
    }

    async function forget(expired: boolean) {
      if (cancelled) return;
      if (stored) await forgetJob(jobId, stored.token).catch(() => undefined);
      unavailable(expired);
    }

    function checkExpiry(): boolean {
      clearTimeout(expiry);
      const remaining = stored?.expiresAt ? Date.parse(stored.expiresAt) - Date.now() : NaN;
      if (!Number.isFinite(remaining)) return false;
      if (remaining <= 0) {
        void forget(true);
        return true;
      }
      expiry = setTimeout(checkExpiry, Math.min(remaining, 86400000));
      return false;
    }

    function storageError() {
      patch({
        phase: 'error',
        error: {
          code: 'device_storage',
          message: 'Could not open this analysis on your device. Please try again.',
          retryable: true,
        },
      });
      stop();
    }

    // A completed analysis is never re-ranked when the app resumes. Remove old
    // recommendations using a cheap status read and a local timer for the next deadline.
    function displayFinished(saved: CompletedAnalysis, job: AnalysisJob, offline = false) {
      if (cancelled || checkExpiry()) return;
      const previous = new Map(saved.job.candidates.map((c) => [c.bid_number, c]));
      const current = new Map(job.candidates.map((c) => [c.bid_number, c]));
      const original = saved.best.recommendations ?? saved.best.best_three;
      const now = Date.now();
      const visible = original.filter((rec) => {
        const before = previous.get(rec.bid_number);
        const live = current.get(rec.bid_number);
        return (
          live &&
          live.is_open !== false &&
          live.state !== 'not_read' &&
          (!before?.listing_revision || before.listing_revision === live.listing_revision) &&
          (!rec.end_at || Date.parse(rec.end_at) > now)
        );
      });
      const changed = Boolean(saved.changed || visible.length !== original.length);
      const best = { ...saved.best, recommendations: visible, best_three: visible.slice(0, 3) };
      const finished = { ...job, status: 'complete' as const };
      const updated = { ...saved, best, job: finished, changed };
      bestCache.set(jobId, updated);
      if (bestCache.size > MAX_JOBS) bestCache.delete(bestCache.keys().next().value!);
      patch({ phase: 'complete', job: finished, best, shortlistChanged: changed, offline });
      clearTimeout(timer);
      const next = Math.min(
        ...visible.map((rec) => (rec.end_at ? Date.parse(rec.end_at) : Infinity)),
      );
      if (active && Number.isFinite(next) && next - now < 86400000) {
        timer = setTimeout(
          () => displayFinished(updated, finished, offline),
          Math.max(next - now, 1),
        );
      }
    }

    async function refreshSaved(saved: CompletedAnalysis) {
      if (cancelled || !stored || !active || busy || checkExpiry()) return;
      busy = true;
      clearTimeout(timer);
      try {
        const job = await api.job(jobId, stored.token);
        if (cancelled) return;
        stored.expiresAt = job.expires_at;
        displayFinished(saved, job);
      } catch (error) {
        if (error instanceof ApiClientError && (error.status === 404 || error.status === 410)) {
          await forget(error.status === 410);
        } else {
          displayFinished(saved, saved.job, true);
        }
      } finally {
        busy = false;
      }
    }

    async function tick() {
      if (
        cancelled ||
        !stored ||
        stored.awaitingPreferences ||
        !active ||
        busy ||
        complete ||
        checkExpiry()
      )
        return;
      busy = true;
      clearTimeout(timer);
      const { token } = stored;
      let next = POLL_MS;
      try {
        const job = await api.job(jobId, token);
        if (cancelled) return;
        if (job.expires_at !== stored.expiresAt) {
          stored.expiresAt = job.expires_at;
          if (checkExpiry()) return;
          // The server's expiry is authoritative, including after an idempotent replay.
          await updateJob(jobId, token, { expiresAt: job.expires_at });
          if (cancelled) return;
        }
        patch({ phase: 'processing', job, offline: false, error: null });
        if (active && job.status !== 'processing' && job.batch_end > expandedThrough) {
          patch({ phase: 'ranking' });
          // Jobs created before answer snapshots were introduced use the saved preferences.
          stored.preferences ??= await loadPreferences();
          if (cancelled || !active) return;
          const input = toRankPreferences(stored.preferences);
          if (stored.includeSearchIntent && job.accepts_search_intent) {
            input.search_intent = stored.query;
          }
          const best = await api.rank(jobId, token, input);
          if (cancelled || checkExpiry()) return;
          if (best.status === 'complete') {
            complete = true;
            // Prevent future token refreshes from opting a finished shortlist back in.
            void updateJob(jobId, token, { notificationStatus: 'finished' }).catch(() => undefined);
            displayFinished({ createdAt: stored.createdAt, job, best }, job);
            return;
          }
          expandedThrough = job.batch_end;
          patch({ phase: 'processing', best });
          void registerForJobNotifications(api, jobId, token, { prompt: false });
          next = (best.retry_after_seconds ?? 2) * 1000;
        }
        failures = 0;
      } catch (error) {
        if (cancelled) return;
        if (!(error instanceof ApiClientError)) return storageError();
        if (error.status === 410 || error.status === 404) {
          await forget(error.status === 410);
          return;
        }
        const { code, retryable, retryAfterSeconds } = error;
        if (code === 'batch_not_ready') {
          patch({ phase: 'processing' });
          next = (retryAfterSeconds ?? 2) * 1000;
        } else {
          // The first slow read after a notification tap already has a scheduled
          // retry. Show reconnection progress and surface an error if it persists.
          const offline =
            code === 'network_error' || (code === 'timeout' && retryable && failures === 0);
          patch({
            phase: offline ? 'processing' : 'error',
            offline,
            error: offline ? null : { code, retryable, message: friendlyError(code) },
          });
          if (!retryable) return;
          // Never shorten a server-imposed Retry-After, even for a long rate limit.
          failures += 1;
          next = Math.max(
            (retryAfterSeconds ?? 0) * 1000,
            Math.min(POLL_MS * 2 ** failures, MAX_BACKOFF_MS),
          );
        }
      } finally {
        busy = false;
      }
      if (!cancelled && active) timer = setTimeout(() => void tick(), next);
    }

    async function load() {
      stored = await loadJob(jobId);
      if (cancelled) return;
      if (!stored) return unavailable(false);
      if (checkExpiry()) return;
      if (stored.awaitingPreferences) {
        // Opening a link must not rank a draft with a different set of answers.
        patch({ phase: 'preferences', query: stored.query });
        return;
      }
      patch({ query: stored.query });
      const cached = bestCache.get(jobId);
      if (cached?.createdAt === stored.createdAt) {
        complete = true;
        await refreshSaved(cached);
        return;
      }
      await tick();
    }

    const clear = () => unavailable(false);
    onClear.add(clear);
    void load().catch(storageError);
    const sub = AppState.addEventListener('change', (next: AppStateStatus) => {
      if (cancelled) return;
      const resume = !active && next === 'active';
      active = next === 'active';
      if (!active) clearTimeout(timer);
      if (resume && !checkExpiry()) {
        const saved = complete ? bestCache.get(jobId) : null;
        if (saved) void refreshSaved(saved);
        else void tick();
      }
    });
    return () => {
      stop();
      sub.remove();
      onClear.delete(clear);
    };
  }, [api, jobId, attempt]);

  return { ...(state.jobId === jobId ? state : INITIAL), retry };
}
