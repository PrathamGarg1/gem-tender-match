import type { Href } from 'expo-router';

export function tenderHref(bidNumber: string): Href {
  return { pathname: '/tender/[bid]', params: { bid: bidNumber } };
}

export function decodeBid(param: string | string[] | undefined): string {
  const raw = Array.isArray(param) ? param.join('/') : (param ?? '');
  try {
    return decodeURIComponent(raw);
  } catch {
    return raw;
  }
}

/** The last successful catalog publication, manual or scheduled. */
export function relativeCatalogTime(iso: string | null, now: Date = new Date()): string {
  if (!iso) return 'The tender catalog has not been loaded yet.';
  const then = Date.parse(iso);
  if (Number.isNaN(then)) return 'The tender catalog has not been loaded yet.';
  const minutes = Math.max(0, Math.round((now.getTime() - then) / 60000));
  if (minutes < 2) return 'Catalog updated just now';
  if (minutes < 60) return `Catalog updated ${minutes} minutes ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `Catalog updated ${hours} hour${hours === 1 ? '' : 's'} ago`;
  const days = Math.round(hours / 24);
  return `Catalog updated ${days} day${days === 1 ? '' : 's'} ago`;
}
