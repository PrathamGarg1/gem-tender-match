import { AppState, type AppStateStatus } from 'react-native';
import * as Notifications from 'expo-notifications';
import { config } from '../src/config';
import { clearCachedRecommendations } from '../src/analysis';
import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';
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
  searchResponse,
  secureStore,
  storeJob,
} from './helpers';

const PREFS = {
  service_states: ['Maharashtra'],
  capabilities: 'RO plants up to 2000 LPH',
  max_emd_inr: 100000,
  dpiit_startup: true,
  mse: null,
  turnover_lakh: null,
  experience_years: null,
};

let appStateListeners: ((s: AppStateStatus) => void)[] = [];
let appStateSpy: jest.SpyInstance | null = null;

beforeEach(() => {
  resetDevice();
  clearCachedRecommendations();
  appStateListeners = [];
  appStateSpy = jest.spyOn(AppState, 'addEventListener').mockImplementation((_type, listener) => {
    appStateListeners.push(listener as (s: AppStateStatus) => void);
    return { remove: () => undefined } as ReturnType<typeof AppState.addEventListener>;
  });
});

afterEach(() => {
  appStateSpy?.mockRestore();
});

async function advance(ms: number) {
  await act(async () => {
    await jest.advanceTimersByTimeAsync(ms);
  });
}

describe('seller preferences', () => {
  it('stays in SecureStore and is never sent with the search that starts analysis', async () => {
    const api = installApi();
    api.search.mockResolvedValue(searchResponse(50, true));
    api.job.mockResolvedValue(jobState('processing', 10, 2));
    const router = await renderRouter('./app', { initialUrl: '/preferences?q=RO%20plant' });

    expect(await screen.findByText('How your answers are used')).toBeTruthy();
    expect(screen.queryByText(/Amazon Bedrock/)).toBeNull();
    await fireEvent.press(screen.getByLabelText('How your answers are used'));
    expect(screen.getByText(/Amazon Bedrock in the US/)).toBeTruthy();
    expect(api.search).not.toHaveBeenCalled();
    expect(screen.queryByLabelText('Maharashtra')).toBeNull();
    await fireEvent.press(screen.getByLabelText('Show all states and union territories'));
    await fireEvent.press(screen.getByLabelText('Maharashtra'));
    await fireEvent.changeText(
      screen.getByTestId('capabilities-input'),
      'RO plants up to 2000 LPH',
    );
    await fireEvent.changeText(screen.getByTestId('emd-input'), '1,00,000');
    await fireEvent.press(screen.getByTestId('startup-Yes'));
    await fireEvent.press(screen.getByTestId('prefs-submit'));

    await waitFor(() => expect(router.getPathname()).toBe(`/analysis/${JOB_ID}`));
    expect(JSON.parse(secureStore().get('prefs.v1') ?? '{}')).toEqual(PREFS);
    expect(api.search).toHaveBeenCalledTimes(1);
    const [body, idem] = api.search.mock.calls[0]!;
    expect(body).toEqual({ query: 'RO plant', limit: 50, start_analysis: true });
    expect(idem).toMatch(/^[0-9a-f-]{36}$/);
    const stored = JSON.parse(secureStore().get(`job.${JOB_ID}`) ?? '{}');
    expect(stored.token).toBe(JOB_TOKEN);
    expect(api.rank).not.toHaveBeenCalled();

    await waitFor(() => expect(api.registerNotification).toHaveBeenCalledTimes(1));
    const [jobId, token, registration] = api.registerNotification.mock.calls[0]!;
    expect([jobId, token]).toEqual([JOB_ID, JOB_TOKEN]);
    expect(registration).toEqual({
      platform: expect.stringMatching(/^(android|ios_sandbox)$/),
      native_device_token: 'native-device-token-123456',
    });
    await waitFor(() => expect(secureStore().has('push.v1')).toBe(true));
    const push = secureStore().get('push.v1') ?? '';
    expect(JSON.parse(push).jobIds).toEqual([JOB_ID]);
    expect(push).not.toContain('native-device-token');
  });

  it('skips the permission prompt when the build has no push configuration', async () => {
    const api = installApi();
    api.search.mockResolvedValue(searchResponse(50, true));
    api.job.mockResolvedValue(jobState('processing', 10, 2));
    const prompts = jest.mocked(Notifications.requestPermissionsAsync).mock.calls.length;
    config.pushAvailable = false;
    try {
      const router = await renderRouter('./app', { initialUrl: '/preferences?q=RO%20plant' });
      await fireEvent.press(await screen.findByTestId('prefs-submit'));
      await waitFor(() => expect(router.getPathname()).toBe(`/analysis/${JOB_ID}`));
      expect(await screen.findByTestId('progress-title')).toBeTruthy();
      expect(jest.mocked(Notifications.requestPermissionsAsync).mock.calls).toHaveLength(prompts);
      expect(api.registerNotification).not.toHaveBeenCalled();
      expect(secureStore().has('push.v1')).toBe(false);
    } finally {
      config.pushAvailable = true;
    }
  });

  it('keeps working without notifications when permission is denied', async () => {
    const api = installApi();
    notificationState().requestResult = 'denied';
    api.search.mockResolvedValue(searchResponse(50, true));
    api.job.mockResolvedValue(jobState('processing', 10, 2));
    const router = await renderRouter('./app', { initialUrl: '/preferences?q=RO%20plant' });
    await fireEvent.press(await screen.findByTestId('prefs-submit'));
    await waitFor(() => expect(router.getPathname()).toBe(`/analysis/${JOB_ID}`));
    await waitFor(() => expect(notificationState().permission).toBe('denied'));
    expect(api.registerNotification).not.toHaveBeenCalled();
    expect(secureStore().has('push.v1')).toBe(false);
    expect(await screen.findByTestId('progress-title')).toBeTruthy();
  });

  it('shows the friendly abuse-limit message and does not navigate', async () => {
    const api = installApi();
    api.search.mockRejectedValue(apiError(429, 'active_job_exists', true, 120));
    const router = await renderRouter('./app', { initialUrl: '/preferences?q=AC' });
    await fireEvent.press(await screen.findByTestId('prefs-submit'));
    expect(await screen.findByTestId('prefs-error')).toHaveTextContent(
      /An analysis is already running from this network.*try again in about 2 min/,
    );
    expect(router.getPathname()).toBe('/preferences');
    expect(secureStore().has('jobs.v1')).toBe(false);
  });

  it('explains the analysis limit without promising an immediate retry', async () => {
    const api = installApi();
    api.search.mockRejectedValue(apiError(429, 'rate_limited', true, 2680));
    const router = await renderRouter('./app', { initialUrl: '/preferences?q=AC' });
    await fireEvent.press(await screen.findByTestId('prefs-submit'));
    expect(await screen.findByTestId('prefs-error')).toHaveTextContent(
      /analysis limit\. Try again in about 45 min\. You can still browse tenders\./,
    );
    expect(router.getPathname()).toBe('/preferences');
    expect(api.registerNotification).not.toHaveBeenCalled();
  });
});

describe('analysis progress and adaptive expansion', () => {
  it('polls, ranks once per ready batch with local preferences, expands and shows the partial shortlist', async () => {
    const api = installApi();
    await storeJob();
    notificationState().permission = 'granted';
    secureStore().set('prefs.v1', JSON.stringify(PREFS));
    api.job
      .mockResolvedValueOnce(jobState('processing', 10, 3))
      .mockResolvedValueOnce(jobState('batch_ready', 10, 10))
      .mockResolvedValueOnce(jobState('processing', 20, 12))
      .mockResolvedValue(jobState('batch_ready', 20, 20));
    api.rank
      .mockResolvedValueOnce(
        best('expanding', [recommendation(1, { strong_match: false, fit_score: 60 })]),
      )
      .mockResolvedValueOnce(
        best('complete', [
          recommendation(1),
          recommendation(2, {
            blockers: ['Requires 50 lakh turnover; you have 10.'],
            strong_match: false,
          }),
          recommendation(3, {
            cautions: ['MSE relaxation is partial.'],
            warnings: ['Some scanned pages could not be read.'],
          }),
        ]),
      );

    await renderRouter('./app', { initialUrl: `/analysis/${JOB_ID}` });
    expect(await screen.findByTestId('progress-title')).toHaveTextContent('Checking bid documents');
    expect(screen.getByLabelText('3 of 10 tenders checked')).toBeTruthy();
    expect(screen.getByText('All 10 tenders')).toBeTruthy();
    expect(screen.getByLabelText('Open RO plant 500 LPH supply 1')).toBeTruthy();
    expect(screen.queryByText(/View all .*tenders/)).toBeNull();
    expect(screen.getAllByLabelText('Status: OCR on scanned pages').length).toBeGreaterThan(0);

    await advance(2000);
    await waitFor(() => expect(api.rank).toHaveBeenCalledTimes(1));
    expect(api.rank).toHaveBeenCalledWith(JOB_ID, JOB_TOKEN, PREFS);
    expect(await screen.findByTestId('expanding')).toHaveTextContent(
      /Reading candidates 11-20 next/,
    );
    expect(screen.getByText('Best so far')).toBeTruthy();
    // The server forgets a registration once it notifies, so each expansion batch registers again.
    await waitFor(() => expect(api.registerNotification).toHaveBeenCalledTimes(1));
    expect(api.registerNotification.mock.calls[0]![0]).toBe(JOB_ID);

    await advance(2000);
    expect(await screen.findByTestId('progress-title')).toHaveTextContent('Checking bid documents');
    await advance(2000);
    await waitFor(() => expect(api.rank).toHaveBeenCalledTimes(2));

    expect(await screen.findByText('Your best matches')).toBeTruthy();
    expect(screen.getByText('Requires 50 lakh turnover; you have 10.')).toBeTruthy();
    expect(screen.getByText('MSE relaxation is partial.')).toBeTruthy();
    expect(screen.queryByText('Some scanned pages could not be read.')).toBeNull();
    expect(screen.getAllByText('₹50,000').length).toBe(3);
    expect(screen.getAllByText('Full relaxation').length).toBe(3);
    expect(screen.getByTestId('complete-note')).toHaveTextContent(/we never suggest a bid price/i);
    expect(screen.queryByText(/quote|bid price of/i)).toBeNull();

    const calls = api.job.mock.calls.length;
    await advance(10000);
    expect(api.job.mock.calls.length).toBe(calls);
    for (const call of api.job.mock.calls)
      expect(JSON.stringify(call)).not.toContain('Maharashtra');
  });

  it('pauses polling in the background and resumes immediately when the app returns', async () => {
    const api = installApi();
    await storeJob();
    api.job.mockResolvedValue(jobState('processing', 10, 4));
    await renderRouter('./app', { initialUrl: `/analysis/${JOB_ID}` });
    await screen.findByTestId('progress-title');
    const before = api.job.mock.calls.length;

    await act(async () => appStateListeners.forEach((l) => l('background')));
    await advance(20000);
    expect(api.job.mock.calls.length).toBe(before);

    await act(async () => appStateListeners.forEach((l) => l('active')));
    await waitFor(() => expect(api.job.mock.calls.length).toBe(before + 1));
  });

  it.each(['network_error', 'timeout'])('recovers after %s with backoff', async (code) => {
    const api = installApi();
    await storeJob();
    api.job
      .mockResolvedValueOnce(jobState('processing', 10, 1))
      .mockRejectedValueOnce(apiError(0, code, true))
      .mockResolvedValue(jobState('processing', 10, 5));
    await renderRouter('./app', { initialUrl: `/analysis/${JOB_ID}` });
    await screen.findByTestId('progress-title');
    await advance(2000);
    expect(await screen.findByTestId('analysis-offline')).toBeTruthy();
    await advance(4000);
    await waitFor(() => expect(screen.queryByTestId('analysis-offline')).toBeNull());
    expect(screen.getByLabelText('5 of 10 tenders checked')).toBeTruthy();
  });

  it('offers manual retry if the status read times out twice', async () => {
    const api = installApi();
    await storeJob();
    api.job.mockRejectedValue(apiError(0, 'timeout', true));
    await renderRouter('./app', { initialUrl: `/analysis/${JOB_ID}` });
    await screen.findByTestId('analysis-offline');
    await advance(4000);
    expect(await screen.findByTestId('analysis-error')).toBeTruthy();
    expect(api.rank).not.toHaveBeenCalled();
  });

  it('explains a lost job token without calling the API', async () => {
    const api = installApi();
    await renderRouter('./app', { initialUrl: `/analysis/${JOB_ID}` });
    expect(await screen.findByTestId('token-missing')).toHaveTextContent(
      /stored only on the phone that started it/,
    );
    expect(api.job).not.toHaveBeenCalled();
  });

  it('handles an expired job (410) and forgets its token', async () => {
    const api = installApi();
    await storeJob();
    api.job.mockRejectedValue(apiError(410, 'job_expired'));
    await renderRouter('./app', { initialUrl: `/analysis/${JOB_ID}` });
    expect(await screen.findByTestId('job-expired')).toHaveTextContent(/This analysis has expired/);
    expect(secureStore().has(`job.${JOB_ID}`)).toBe(false);
  });

  it('offers a retry when ranking is temporarily unavailable', async () => {
    const api = installApi();
    await storeJob();
    api.job.mockResolvedValue(jobState('batch_ready', 10, 10));
    api.rank
      .mockRejectedValueOnce(apiError(503, 'ranking_unavailable', true, 5))
      .mockResolvedValue(best('complete', [recommendation(1)]));
    await renderRouter('./app', { initialUrl: `/analysis/${JOB_ID}` });
    expect(await screen.findByTestId('analysis-error')).toHaveTextContent(
      /Ranking is temporarily unavailable/,
    );
    await fireEvent.press(screen.getByLabelText('Try again'));
    expect(await screen.findByText('Your best matches')).toBeTruthy();
    expect(api.rank).toHaveBeenCalledTimes(2);
  });
});
