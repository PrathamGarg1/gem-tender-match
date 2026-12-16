import { goods, services } from '../assets/supply/directory.json';

export const cleanLabel = (s: string) => s.trim().replace(/\s+/gu, ' ');
export const normal = (s: string) => cleanLabel(s).toLowerCase();
const fold = (s: string) =>
  normal(s)
    .replace(/[-/,().&]+/gu, ' ')
    .replace(/\s+/gu, ' ')
    .trim();
const choices = [
  ...services.map((name) => ({ name, kind: 'Service' })),
  ...goods.map((name) => ({ name, kind: 'Product' })),
].map((row) => ({ ...row, key: fold(row.name) }));
export const directorySize = choices.length;

// Keep the seller's exact text available even when there are close suggestions.
export function suggest(term: string, limit = 8) {
  const q = fold(term);
  if (q.length < 2) return [];
  const words = q.split(' ');
  const matches = choices.filter((row) => words.every((word) => row.key.includes(word)));
  const cost = (key: string) =>
    key === q ? 0 : key.startsWith(q) ? 1 : key.includes(' ' + q) ? 2 : 3;
  matches.sort((a, b) => cost(a.key) - cost(b.key) || a.key.length - b.key.length);
  return matches.slice(0, limit);
}
