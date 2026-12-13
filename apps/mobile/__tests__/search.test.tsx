import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';
import { apiError, installApi, resetDevice, searchResponse, secureStore } from './helpers';

beforeEach(() => {
  resetDevice();
});

describe('home and search', () => {
  it('shows the open-tender feed with a calm catalog time', async () => {
    const api = installApi();
    await renderRouter('./app', { initialUrl: '/' });
    expect(await screen.findByText('RO plant 500 LPH supply 1')).toBeTruthy();
    expect(screen.getByTestId('catalog-time')).toHaveTextContent('Catalog updated 3 hours ago');
    expect(api.feed).toHaveBeenCalledWith({ cursor: null, limit: 30 });
  });

  it('navigates to results and shows the top 50 without starting document analysis', async () => {
    const api = installApi();
    api.search.mockResolvedValue(searchResponse(50, false));
    const router = await renderRouter('./app', { initialUrl: '/' });
    await fireEvent.changeText(await screen.findByTestId('search-input'), '  RO plant ');
    await fireEvent.press(screen.getByTestId('search-submit'));
    await waitFor(() => expect(router.getPathname()).toBe('/results'));
    expect(router.getSearchParams()).toEqual({ q: 'RO plant' });
    expect(await screen.findByTestId('results-count')).toHaveTextContent(
      'Top 50 title and category matches. Documents have not been read yet.',
    );
    expect(api.search).toHaveBeenCalledTimes(1);
    expect(api.search).toHaveBeenCalledWith({
      query: 'RO plant',
      limit: 50,
      start_analysis: false,
    });
    expect(api.job).not.toHaveBeenCalled();
    expect(api.rank).not.toHaveBeenCalled();
    expect(screen.getAllByLabelText('Status: Not read yet').length).toBeGreaterThan(0);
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
    expect(await screen.findByTestId('results-count')).toHaveTextContent(/^Top 5 /);
  });

  it('shows an empty state with acronym guidance', async () => {
    const api = installApi();
    api.search.mockResolvedValue(searchResponse(0, false));
    await renderRouter('./app', { initialUrl: '/results?q=zzzz' });
    expect(await screen.findByText('No open tenders matched.')).toBeTruthy();
    expect(screen.queryByTestId('find-best')).toBeNull();
  });
});
