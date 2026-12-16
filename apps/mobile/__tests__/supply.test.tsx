import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';
import { INDIAN_STATES_AND_UTS } from '@onbusiness/shared-types';
import { directorySize, suggest } from '../src/directory';
import { deleteAllLocalData, loadSupplies, loadPreferences, savePreferences } from '../src/storage';
import { installApi, resetDevice, jobState, searchResponse, recommendation, best } from './helpers';
import { clearShortlists } from '../src/shortlist';
import { clearCachedRecommendations } from '../src/analysis';
beforeEach(() => {
  resetDevice();
  clearShortlists();
  clearCachedRecommendations();
});
it('looks up real product and service names and includes every state and UT', () => {
  expect(directorySize).toBeGreaterThan(11000);
  expect(suggest('drip irrigation').some((row) => row.kind === 'Product')).toBe(true);
  expect(suggest('3D printing service')[0]?.kind).toBe('Service');
  expect(new Set(INDIAN_STATES_AND_UTS).size).toBe(36);
});
it('preserves custom intent, checks one item at a time and waits for confirmation', async () => {
  const api = installApi();
  api.search
    .mockResolvedValueOnce(searchResponse(50, false))
    .mockResolvedValueOnce(searchResponse(50, true));
  api.job.mockResolvedValue({ ...jobState('batch_ready', 50, 50), accepts_search_intent: true });
  api.rank.mockResolvedValue(best('complete', [recommendation(1)]));
  const q = 'Drip irrigation tubing 16 mm';
  const press = async (id: string) => fireEvent.press(await screen.findByTestId(id));
  await renderRouter('./app', { initialUrl: '/' });
  await press('choose-products');
  await fireEvent.press(await screen.findByLabelText('Solar lights'));
  await fireEvent.changeText(screen.getByTestId('supply-name'), ' ' + q + ' ');
  await press('custom-add');
  await fireEvent.changeText(screen.getByTestId('supply-name'), q.toUpperCase());
  expect(screen.queryByTestId('custom-add')).toBeNull();
  await press('supply-next');
  await fireEvent.changeText(await screen.findByTestId('supply-location'), 'guja');
  await fireEvent.press(screen.getByLabelText('Gujarat'));
  await press('supply-next');
  await press('supply-2-0');
  await press('supply-next');
  await press('supply-3-1');
  await press('supply-next');
  await screen.findByTestId('edit-supplies');
  expect(await loadSupplies()).toEqual(['Solar lights', q]);
  expect(await loadPreferences()).toMatchObject({
    mse: true,
    dpiit_startup: false,
    service_states: ['Gujarat'],
  });
  expect(api.search).not.toHaveBeenCalled();
  await fireEvent.press(screen.getByLabelText(q));
  await press('find-best');
  const field = await screen.findByTestId('capabilities-input');
  expect(api.search.mock.calls.map(([s]) => s)).toEqual([
    { query: q, start_analysis: false, limit: 50 },
  ]);
  const details = 'Delivery within 80 km of Kheda. Installation included.';
  await fireEvent.changeText(field, details);
  await fireEvent.changeText(screen.getByTestId('emd-input'), '40000');
  await press('prefs-submit');
  await waitFor(() => expect(api.rank).toHaveBeenCalledTimes(1));
  expect(api.search.mock.calls[1]?.[0]).toEqual({ query: q, start_analysis: true, limit: 50 });
  expect(api.rank.mock.calls[0]?.[2]).toMatchObject({
    search_intent: q,
    capabilities: details,
    mse: true,
    dpiit_startup: false,
    service_states: ['Gujarat'],
    max_emd_inr: 40000,
  });
  await deleteAllLocalData();
  expect(await loadSupplies()).toBeNull();
});

it('shows the parakeet and illustrated categories after an upgrade without losing the business profile', async () => {
  const api = installApi();
  const previous = { ...(await loadPreferences()), service_states: ['Gujarat'], mse: true };
  await savePreferences(previous);
  await renderRouter('./app', { initialUrl: '/' });
  expect(await screen.findByTestId('seller-brand')).toBeTruthy();
  await fireEvent.press(await screen.findByTestId('supply-skip'));
  expect(await screen.findByLabelText('Solar lights')).toBeTruthy();
  await fireEvent.press(screen.getByTestId('edit-supplies'));
  await fireEvent.press(await screen.findByLabelText('Solar lights'));
  await fireEvent.press(screen.getByTestId('supply-skip'));
  await screen.findByTestId('edit-supplies');
  expect(await loadPreferences()).toEqual(previous);
  expect(await loadSupplies()).toEqual([]);
  expect(api.search).not.toHaveBeenCalled();
});
