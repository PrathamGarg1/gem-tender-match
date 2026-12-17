import { AppState, type AppStateStatus } from 'react-native';
import { act, fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';
import { apiError, installApi, resetDevice, searchResponse, secureStore, summary } from './helpers';

beforeEach(() => {
  resetDevice();
  secureStore().set('seller.supplies.v1', '0');
});

describe('home and search', () => {
  it('filters closed rows and checks the catalog version on resume before resetting pagination', async () => {
    const api = installApi();
    const listeners = new Set<(state: AppStateStatus) => void>();
    const original = AppState.addEventListener;
    AppState.addEventListener = (_type, callback) => {
      const listener = callback as (state: AppStateStatus) => void;
      listeners.add(listener);
      return { remove: () => listeners.delete(listener) } as ReturnType<typeof original>;
    };
    try {
      const initial = {
        items: [summary(1), { ...summary(2), is_open: false }],
        catalog_version: 1,
        next_cursor: null,
        last_refreshed_at: new Date().toISOString(),
      };
      api.feed.mockResolvedValueOnce(initial).mockResolvedValue({
        ...initial,
        items: [summary(3)],
        catalog_version: 2,
      });
      await renderRouter('./app', { initialUrl: '/' });
      await screen.findByText('RO plant 500 LPH supply 1');
      expect(screen.queryByText('RO plant 500 LPH supply 2')).toBeNull();
      await act(async () => listeners.forEach((listener) => listener('background')));
      await act(async () => listeners.forEach((listener) => listener('active')));
      expect(await screen.findByText('RO plant 500 LPH supply 3')).toBeTruthy();
      expect(screen.queryByText('RO plant 500 LPH supply 1')).toBeNull();
      expect(api.feed).toHaveBeenCalledWith({ limit: 1 });
      expect(api.search).not.toHaveBeenCalled();
    } finally {
      AppState.addEventListener = original;
    }
  });

  it('hides closed results including the shortlist action when every deadline passed', async () => {
    const api = installApi();
    const old = searchResponse(1, false);
    old.candidates[0]!.end_at = '2020-01-01T10:00:00Z';
    api.search.mockResolvedValue(old);
    await renderRouter('./app', { initialUrl: '/results?q=RO' });
    expect(await screen.findByText('No open tenders matched.')).toBeTruthy();
    expect(screen.queryByTestId('find-best')).toBeNull();
    expect(api.rank).not.toHaveBeenCalled();
  });

  it('shows the open-tender feed with a calm catalog time', async () => {
    const api = installApi();
    await renderRouter('./app', { initialUrl: '/' });
    expect(await screen.findByText('RO plant 500 LPH supply 1')).toBeTruthy();
    expect(screen.getByTestId('catalog-time')).toHaveTextContent('Catalog updated 3 hours ago');
    expect(api.feed).toHaveBeenCalledWith({ cursor: null, limit: 30, sort: 'closing_soon' });
  });

  it('navigates to results and shows the top 50 without starting document analysis', async () => {
    const api = installApi();
    api.search.mockResolvedValue(searchResponse(50, false));
    const router = await renderRouter('./app', { initialUrl: '/' });
    await fireEvent.press(await screen.findByTestId('search-submit'));
    expect(screen.getByText(/Enter at least 2 characters/)).toBeTruthy();
    expect(api.search).not.toHaveBeenCalled();
    await fireEvent.changeText(await screen.findByTestId('search-input'), '  RO plant ');
    expect(screen.queryByText(/Enter at least 2 characters/)).toBeNull();
    await fireEvent.press(screen.getByTestId('search-submit'));
    await waitFor(() => expect(router.getPathname()).toBe('/results'));
    expect(router.getSearchParams()).toEqual({ q: 'RO plant' });
    expect(await screen.findByTestId('results-count')).toHaveTextContent('50 open tenders');
    expect(api.search).toHaveBeenCalledTimes(1);
    expect(api.search).toHaveBeenCalledWith({
      query: 'RO plant',
      limit: 50,
      start_analysis: false,
    });
    expect(api.job).not.toHaveBeenCalled();
    expect(api.rank).not.toHaveBeenCalled();
    expect(screen.getByLabelText('Advanced Search')).toBeTruthy();
  });

  it('keeps recent searches on the device only', async () => {
    const api = installApi();
    api.search.mockResolvedValue(searchResponse(3, false));
    await renderRouter('./app', { initialUrl: '/results?q=UPS%2010%20KVA' });
    await screen.findByTestId('results-count');
    expect(JSON.parse(secureStore().get('recent.v1') ?? '[]')).toEqual(['UPS 10 KVA']);
    for (const call of api.feed.mock.calls) expect(JSON.stringify(call)).not.toContain('UPS');
  });

  it('shows a friendly retry state when offline and recovers', async () => {
    const api = installApi();
    api.search
      .mockRejectedValueOnce(apiError(0, 'network_error', true))
      .mockResolvedValue(searchResponse(5, false));
    await renderRouter('./app', { initialUrl: '/results?q=AC' });
    expect(
      await screen.findByText('You appear to be offline. Check your connection and try again.'),
    ).toBeTruthy();
    await fireEvent.press(screen.getByLabelText('Try again'));
    expect(await screen.findByTestId('results-count')).toHaveTextContent(/^5 open tenders/);
  });

  it('shows an empty state with acronym guidance', async () => {
    const api = installApi();
    api.search.mockResolvedValue(searchResponse(0, false));
    await renderRouter('./app', { initialUrl: '/results?q=zzzz' });
    expect(await screen.findByText('No open tenders matched.')).toBeTruthy();
    expect(screen.queryByTestId('find-best')).toBeNull();
  });
});
