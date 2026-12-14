import { describe, expect, it } from 'vitest';
import {
  deepLinkForJob,
  formatInr,
  formatIst,
  friendlyError,
  parseJobDeepLink,
  READ_STATUS_LABELS,
} from './index';

describe('shared helpers', () => {
  it('formats UTC instants in Asia/Kolkata', () => {
    expect(formatIst('2026-12-20T09:30:00Z')).toContain('03:00');
    expect(formatIst('2026-12-20T09:30:00Z')).toContain('IST');
    expect(formatIst(null)).toBe('Not stated');
  });

  it('formats rupees with Indian grouping', () => {
    expect(formatInr(1234567)).toBe('₹12,34,567');
    expect(formatInr(null)).toBe('Not stated');
  });

  it('round-trips job deep links and rejects others', () => {
    const id = '7f0a3c1e-1111-4a4a-9b9b-123456789abc';
    expect(parseJobDeepLink(deepLinkForJob('onbusinessgem', id), 'onbusinessgem')).toBe(id);
    expect(parseJobDeepLink('onbusinessgem://analysis/../../etc', 'onbusinessgem')).toBeNull();
    expect(parseJobDeepLink('onbusinessgem://analysis/%E0%A4%A', 'onbusinessgem')).toBeNull();
    expect(parseJobDeepLink('https://example.com/analysis/abc', 'onbusinessgem')).toBeNull();
  });

  it('maps every stable error code to a friendly message', () => {
    expect(friendlyError('queue_full')).toMatch(/busy/);
    expect(friendlyError('unknown_code')).toMatch(/Something went wrong/);
  });

  it('labels every read status', () => {
    expect(Object.keys(READ_STATUS_LABELS)).toHaveLength(10);
  });
});
