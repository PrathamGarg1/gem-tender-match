import { Linking } from 'react-native';
import { fireEvent, renderRouter, screen, waitFor } from 'expo-router/testing-library';
import { config } from '../src/config';
import { advanceOffer, checkoutPage, OFFER_DURATION, OFFER_KEY, timeLeft } from '../src/offer';
import { deleteAllLocalData, offerDeadline } from '../src/storage';
import { installApi, resetDevice, searchResponse, secureStore } from './helpers';

const direct = 'in.onbusiness.gemtendermatch.direct';
const page = 'https://pages.razorpay.com/test_lifetime';
const original = config.lifetimePage;
beforeEach(() => resetDevice());
afterEach(() => {
  config.lifetimePage = original;
  jest.restoreAllMocks();
});

it('only routes web and standalone Android to a configured hosted checkout', () => {
  expect(checkoutPage('android', direct, page)).toBe(page);
  expect(checkoutPage('web', undefined, page)).toBe(page);
  for (const invalid of [
    undefined,
    '',
    'https://pages.razorpay.com.evil.example/test',
    'https://pages.razorpay.com@other.com/test',
    page + '?redirect=other',
    'http://rzp.io/l/x',
  ]) {
    expect(checkoutPage('web', undefined, invalid)).toBeNull();
  }
  expect(checkoutPage('ios', direct, page)).toBeNull();
  expect(checkoutPage('android', 'in.onbusiness.gemtendermatch', page)).toBeNull();
});

it('measures 10h37 from successful search five, even across overlapping writes and resumes', async () => {
  const deadlines = await Promise.all(Array.from({ length: 6 }, () => offerDeadline(true)));
  expect(deadlines.slice(0, 4)).toEqual([null, null, null, null]);
  const end = deadlines[4]!;
  expect(deadlines[5]).toBe(end);
  expect(await offerDeadline(false)).toBe(end);
  expect(OFFER_DURATION).toBe(38220000);
  expect(timeLeft(end, end - OFFER_DURATION)).toBe('10:37:00');
  expect(timeLeft(end, end - OFFER_DURATION + 1000)).toBe('10:36:59');
  expect(timeLeft(end, end - 1)).toBe('00:00:01');
  expect(timeLeft(end, end)).toBeNull();
  expect(advanceOffer({ searches: 5, endsAt: end }, true, end + 10000).endsAt).toBe(end);
  await deleteAllLocalData();
  expect(secureStore().has(OFFER_KEY)).toBe(false);
});

it('shows one sticky offer on real results, with no extra count on reload or unverified unlock', async () => {
  const api = installApi();
  config.lifetimePage = page;
  const open = jest.spyOn(Linking, 'openURL').mockResolvedValue(undefined);
  api.search.mockResolvedValue(searchResponse(2, false));
  await Promise.all([1, 2, 3].map(() => offerDeadline(true)));
  await renderRouter('./app', { initialUrl: '/results?q=solar' });
  await waitFor(() => expect(JSON.parse(secureStore().get(OFFER_KEY)!).searches).toBe(4));
  await fireEvent(
    screen.getByTestId('results-list').children[0] as ReturnType<typeof screen.getByTestId>,
    'refresh',
  );
  await waitFor(() => expect(api.search).toHaveBeenCalledTimes(2));
  expect(screen.queryByTestId('lifetime-offer')).toBeNull();
  await screen.unmount();
  await renderRouter('./app', { initialUrl: '/results?q=lights' });
  await fireEvent.press(await screen.findByTestId('lifetime-offer'));
  expect(open).toHaveBeenCalledWith(page);
  expect(screen.getByText('Unlimited queries')).toBeTruthy();
});

it('never counts an empty result', async () => {
  const api = installApi();
  config.lifetimePage = page;
  api.search.mockResolvedValue(searchResponse(0, false));
  await renderRouter('./app', { initialUrl: '/results?q=empty' });
  await screen.findByText('Back to search');
  expect(secureStore().has(OFFER_KEY)).toBe(false);
});
