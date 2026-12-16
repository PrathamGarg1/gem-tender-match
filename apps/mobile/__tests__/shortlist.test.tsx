import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';
import { clearCachedRecommendations } from '../src/analysis';
import { clearShortlists, prepareShortlist } from '../src/shortlist';
import { deleteAllLocalData, loadJob, saveJob } from '../src/storage';
import { isDocumentUrl } from '@onbusiness/shared-types';
import {
  JOB_ID,
  apiError,
  best,
  installApi,
  jobState,
  recommendation,
  resetDevice,
  searchResponse,
} from './helpers';

beforeEach(() => {
  resetDevice();
  clearShortlists();
  clearCachedRecommendations();
});

it('starts one document job and ranks only after a valid final submit', async () => {
  const api = installApi();
  api.search
    .mockResolvedValueOnce(searchResponse(50, false))
    .mockResolvedValueOnce(searchResponse(50, true));
  api.job.mockResolvedValue({ ...jobState('batch_ready', 50, 50), accepts_search_intent: true });
  api.rank.mockResolvedValue({
    ...best(
      'complete',
      [1, 2, 3, 4, 5].map((n) => recommendation(n)),
    ),
    processed_candidates: 50,
  });
  await renderRouter('./app', { initialUrl: '/results?q=RO' });
  await fireEvent.press(await screen.findByTestId('find-best'));
  await screen.findByText(/Confirm below to start checking PDFs/);
  expect(api.search.mock.calls.map(([body]) => body.start_analysis)).toEqual([false]);
  expect(api.rank).not.toHaveBeenCalled();
  expect(await loadJob(JOB_ID)).toBeNull();
  await fireEvent.changeText(screen.getByTestId('emd-input'), '10000000001');
  expect(screen.getByTestId('prefs-submit')).toBeDisabled();
  await fireEvent.changeText(screen.getByTestId('emd-input'), '25,000');
  await fireEvent.press(screen.getByLabelText('Add turnover and experience (optional)'));
  await fireEvent.changeText(screen.getByTestId('turnover-input'), '10000001');
  expect(screen.getByTestId('prefs-submit')).toBeDisabled();
  await fireEvent.changeText(screen.getByTestId('turnover-input'), '35');
  await fireEvent.changeText(screen.getByTestId('experience-input'), '101');
  expect(screen.getByTestId('prefs-submit')).toBeDisabled();
  await fireEvent.changeText(screen.getByTestId('experience-input'), '3');
  await fireEvent.press(screen.getByTestId('prefs-submit'));
  await screen.findByText('5 shortlisted from 50 tenders');
  expect(screen.getAllByLabelText('Open tender detail')).toHaveLength(5);
  expect(api.search.mock.calls.map(([body]) => body.start_analysis)).toEqual([false, true]);
  expect(api.rank).toHaveBeenCalledTimes(1);
  expect(api.rank.mock.calls[0]?.[2]).toMatchObject({
    search_intent: 'RO',
    max_emd_inr: 25000,
    turnover_lakh: 35,
    experience_years: 3,
  });
});

it.each([
  { confirmed: true, supported: false },
  { confirmed: false, supported: true },
])(
  'does not forward an old search to ranking without support and confirmation %j',
  async ({ confirmed, supported }) => {
    const api = installApi();
    api.search.mockResolvedValue(searchResponse(50, true));
    const draft = await prepareShortlist(api, 'RO');
    await saveJob({ ...draft, awaitingPreferences: false, includeSearchIntent: confirmed });
    api.job.mockResolvedValue({
      ...jobState('batch_ready', 50, 50),
      accepts_search_intent: supported,
    });
    api.rank.mockResolvedValue(best('complete', [recommendation(1)]));
    await renderRouter('./app', { initialUrl: '/analysis/' + JOB_ID });
    await screen.findByLabelText('Open tender detail');
    expect(api.rank.mock.calls[0]?.[2]).not.toHaveProperty('search_intent');
  },
);

it('shares rapid taps and replays the same idempotency key after the response is lost', async () => {
  const api = installApi();
  api.search
    .mockRejectedValueOnce(apiError(0, 'network_error', true))
    .mockResolvedValue(searchResponse(50, true));
  const attempt = prepareShortlist(api, 'Solar');
  expect(prepareShortlist(api, 'Solar')).toBe(attempt);
  await expect(attempt).rejects.toMatchObject({ code: 'network_error' });
  const recovered = await prepareShortlist(api, 'Solar');
  expect(api.search.mock.calls[0]?.[1]).toBe(api.search.mock.calls[1]?.[1]);
  clearShortlists();
  expect(await prepareShortlist(api, 'Solar')).toEqual(recovered);
  expect(api.search).toHaveBeenCalledTimes(2);
  await saveJob({ ...recovered, expiresAt: '2020-01-01T00:00:00Z' });
  await prepareShortlist(api, 'Solar');
  expect(api.search).toHaveBeenCalledTimes(3);
});

it('resumes the original draft but never attaches an old one to a new publication', async () => {
  const api = installApi();
  const second = searchResponse(5, true);
  second.catalog_version = 4;
  second.analysis_job!.job_id = '88888888-9999-4444-aaaa-111111111111';
  api.search.mockResolvedValueOnce(searchResponse(3, true)).mockResolvedValueOnce(second);
  const original = await prepareShortlist(api, 'RO', 3);
  expect(await prepareShortlist(api, 'RO')).toEqual(original);
  expect(await prepareShortlist(api, 'RO', 3)).toEqual(original);
  const next = await prepareShortlist(api, 'RO', 4);
  expect(next.jobId).toBe(second.analysis_job!.job_id);
  expect(next.catalogVersion).toBe(4);
  expect(await prepareShortlist(api, 'RO', 4)).toEqual(next);
  expect(api.search).toHaveBeenCalledTimes(2);
  expect(api.rank).not.toHaveBeenCalled();
});

it('cannot rank an unsubmitted draft through a direct link', async () => {
  const api = installApi();
  api.search.mockResolvedValue(searchResponse(50, true));
  await prepareShortlist(api, 'RO');
  await renderRouter('./app', { initialUrl: '/analysis/' + JOB_ID });
  await screen.findByLabelText('Finish preferences');
  expect(api.job).not.toHaveBeenCalled();
  expect(api.rank).not.toHaveBeenCalled();
});

it('does not recreate a job after deletion while the request is in flight', async () => {
  const api = installApi();
  let resolve!: (response: ReturnType<typeof searchResponse>) => void;
  api.search.mockImplementationOnce(
    () =>
      new Promise((done) => {
        resolve = done;
      }),
  );
  const pending = prepareShortlist(api, 'RO');
  await waitFor(() => expect(api.search).toHaveBeenCalledTimes(1));
  clearShortlists();
  await deleteAllLocalData();
  resolve(searchResponse(50, true));
  await expect(pending).rejects.toThrow('Analysis cleared');
  expect(await loadJob(JOB_ID)).toBeNull();
});

it('shows rules-only matches without a fit score or missing document warning', async () => {
  const api = installApi();
  api.search.mockResolvedValue(searchResponse(50, true));
  const draft = await prepareShortlist(api, 'RO');
  await saveJob({ ...draft, awaitingPreferences: false });
  api.job.mockResolvedValue(jobState('batch_ready', 50, 50));
  api.rank.mockResolvedValue({
    ...best('complete', [
      recommendation(1, { strong_match: false, warnings: ['One attachment is missing'] }),
    ]),
    ranking_method: 'rules',
  });
  await renderRouter('./app', { initialUrl: '/analysis/' + JOB_ID });
  await screen.findByTestId('ranking-method');
  expect(screen.queryByText('One attachment is missing')).toBeNull();
  expect(screen.queryByLabelText(/Fit score/)).toBeNull();
  expect(screen.getByLabelText('Result 1')).toBeTruthy();
});

it('opens only trusted document addresses and permits loopback only in the local preview', () => {
  expect(isDocumentUrl('https://bidplus.gem.gov.in/showbidDocument/1')).toBe(true);
  expect(isDocumentUrl('https://gem.gov.in.example.com/1')).toBe(false);
  expect(isDocumentUrl('javascript:alert(1)', true)).toBe(false);
  expect(isDocumentUrl('http://127.0.0.1:8090/showbidDocument/1')).toBe(false);
  expect(isDocumentUrl('http://127.0.0.1:8090/showbidDocument/1', true)).toBe(true);
});
