export const OFFER_DURATION = (10 * 60 + 37) * 60 * 1000;
export const OFFER_KEY = 'lifetime.offer.v1';
export type OfferState = { searches: number; endsAt: number | null };

// Only an operator-supplied, public hosted page. Never take a URL from a search or deep link.
export function checkoutPage(platform: string, androidId?: string, page?: string): string | null {
  if (
    platform !== 'web' &&
    !(platform === 'android' && androidId === 'in.onbusiness.gemtendermatch.direct')
  )
    return null;
  if (!page || !/^https:\/\/(?:pages\.razorpay\.com\/|rzp\.io\/(?:l|rzp)\/)[\w-]+$/.test(page))
    return null;
  return page;
}

export function advanceOffer(saved: OfferState | null, searched: boolean, now: number): OfferState {
  // A completed campaign stays completed, even on a later visit.
  if (saved?.searches === 5) return saved;
  const previous =
    saved && Number.isInteger(saved.searches) && saved.searches >= 0 && saved.searches < 5
      ? saved.searches
      : 0;
  const searches = previous + Number(searched);
  return { searches, endsAt: searches === 5 ? now + OFFER_DURATION : null };
}

export function timeLeft(end: number | null, now: number): string | null {
  if (!end || !Number.isSafeInteger(end) || now >= end || end - now > OFFER_DURATION) return null;
  const seconds = Math.ceil((end - now) / 1000);
  return [Math.floor(seconds / 3600), Math.floor(seconds / 60) % 60, seconds % 60]
    .map((n) => String(n).padStart(2, '0'))
    .join(':');
}
