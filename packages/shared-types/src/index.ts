/**
 * Mobile/admin-safe shared types and pure helpers. No secrets, no server internals.
 */

export const READ_STATUS_LABELS = {
  not_read: 'Not read yet',
  queued: 'Queued',
  fetching_pdf: 'Fetching PDF',
  reading_attachments: 'Reading attachments',
  ocr: 'OCR on scanned pages',
  analysing: 'Analysing',
  ready: 'Ready',
  incomplete: 'Incomplete',
  retrying: 'Retrying',
  failed: 'Could not read',
} as const;

export type ReadStatus = keyof typeof READ_STATUS_LABELS;

export const TERMINAL_READ_STATUSES: ReadonlySet<ReadStatus> = new Set([
  'ready',
  'incomplete',
  'failed',
]);

/** Local-only seller preferences. Stored in SecureStore, sent only to the rank endpoint. */
export interface LocalSellerPreferences {
  service_states: string[];
  capabilities: string;
  max_emd_inr: number | null;
  dpiit_startup: boolean | null;
  mse: boolean | null;
  turnover_lakh: number | null;
  experience_years: number | null;
}

export const EMPTY_PREFERENCES: LocalSellerPreferences = {
  service_states: [],
  capabilities: '',
  max_emd_inr: null,
  dpiit_startup: null,
  mse: null,
  turnover_lakh: null,
  experience_years: null,
};

export const INDIAN_STATES_AND_UTS: readonly string[] = [
  'Andaman and Nicobar Islands',
  'Andhra Pradesh',
  'Arunachal Pradesh',
  'Assam',
  'Bihar',
  'Chandigarh',
  'Chhattisgarh',
  'Dadra and Nagar Haveli and Daman and Diu',
  'Delhi',
  'Goa',
  'Gujarat',
  'Haryana',
  'Himachal Pradesh',
  'Jammu and Kashmir',
  'Jharkhand',
  'Karnataka',
  'Kerala',
  'Ladakh',
  'Lakshadweep',
  'Madhya Pradesh',
  'Maharashtra',
  'Manipur',
  'Meghalaya',
  'Mizoram',
  'Nagaland',
  'Odisha',
  'Puducherry',
  'Punjab',
  'Rajasthan',
  'Sikkim',
  'Tamil Nadu',
  'Telangana',
  'Tripura',
  'Uttar Pradesh',
  'Uttarakhand',
  'West Bengal',
];

/** Friendly messages for stable API error codes. Internal counts are never shown. */
export const ERROR_MESSAGES: Record<string, string> = {
  rate_limited: 'You are going a little fast. Please try again in a moment.',
  no_candidates: 'No matching tenders are still open. Please search again.',
  active_job_exists:
    'An analysis is already running from this network. Please wait for it to finish.',
  queue_full: 'Analysis is busy right now. Please try again in a few minutes.',
  daily_ai_budget_reached:
    'Analysis capacity for today has been reached. Please try again tomorrow.',
  job_expired: 'This analysis has expired. Run the search again to start a new one.',
  job_not_found:
    'This analysis is not available on this device. If app data was cleared, run the search again.',
  ranking_unavailable: 'Ranking is temporarily unavailable. Please try again in a moment.',
  idempotency_conflict: 'That request was already used for a different search. Please try again.',
  idempotency_in_progress: 'Your analysis is still being started. Please wait a moment.',
  analysis_unavailable: 'Analysis is not available right now. Please try again later.',
  batch_not_ready: 'Still reading tenders. We will rank them as soon as they are ready.',
  rank_limit_reached:
    'Ranking was requested too many times for this analysis. Please wait a while.',
  network_error: 'You appear to be offline. Check your connection and try again.',
  timeout: 'The server took too long to respond. Please try again.',
  tender_not_found: 'This tender is no longer available.',
};

export function friendlyError(code: string | undefined): string {
  return (code && ERROR_MESSAGES[code]) || 'Something went wrong. Please try again.';
}

const IST_FORMAT = new Intl.DateTimeFormat('en-IN', {
  timeZone: 'Asia/Kolkata',
  day: '2-digit',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hour12: true,
});

/** Format an ISO-8601 UTC timestamp in Asia/Kolkata. */
export function formatIst(iso: string | null | undefined): string {
  if (!iso) return 'Not stated';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return 'Not stated';
  return `${IST_FORMAT.format(date)} IST`;
}

/** Format whole rupees using Indian digit grouping. */
export function formatInr(rupees: number | null | undefined): string {
  if (rupees === null || rupees === undefined) return 'Not stated';
  return `₹${Math.round(rupees).toLocaleString('en-IN')}`;
}

/** Constrain external document navigation to official links and optional local fixtures. */
export function isDocumentUrl(value: string, allowLocal = false): boolean {
  try {
    const url = new URL(value);
    if (url.username || url.password) return false;
    if (allowLocal && ['127.0.0.1', 'localhost'].includes(url.hostname))
      return url.protocol === 'http:' || url.protocol === 'https:';
    return (
      url.protocol === 'https:' &&
      !url.port &&
      (url.hostname === 'gem.gov.in' || url.hostname.endsWith('.gem.gov.in'))
    );
  } catch {
    return false;
  }
}

export function deepLinkForJob(scheme: string, jobId: string): string {
  return `${scheme}://analysis/${encodeURIComponent(jobId)}`;
}

/** Parse onbusinessgem://analysis/{job_id}. Returns null for anything else. */
export function parseJobDeepLink(url: string, scheme: string): string | null {
  const prefix = `${scheme}://analysis/`;
  if (!url.startsWith(prefix)) return null;
  try {
    const id = decodeURIComponent(url.slice(prefix.length).split(/[?#]/)[0] ?? '');
    return /^[A-Za-z0-9-]{8,64}$/.test(id) ? id : null;
  } catch {
    return null;
  }
}
