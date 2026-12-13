import { describe, expect, it } from 'vitest';
import { contrastRatio, darkColors, lightColors, spacing, textPairs, touchTarget } from './index';

describe('design tokens', () => {
  for (const [name, colors] of [
    ['light', lightColors],
    ['dark', darkColors],
  ] as const) {
    it.each(textPairs)(`${name}: %s on %s meets 4.5:1`, (fg, bg) => {
      expect(contrastRatio(colors[fg], colors[bg])).toBeGreaterThanOrEqual(4.5);
    });
  }

  it('uses an 8 dp rhythm for main steps', () => {
    for (const value of [spacing.sm, spacing.md, spacing.lg, spacing.xl, spacing.xxl]) {
      expect(value % 8).toBe(0);
    }
  });

  it('meets platform touch targets', () => {
    expect(touchTarget.ios).toBeGreaterThanOrEqual(44);
    expect(touchTarget.android).toBeGreaterThanOrEqual(48);
  });

  it('defines the same keys in light and dark', () => {
    expect(Object.keys(darkColors).sort()).toEqual(Object.keys(lightColors).sort());
  });
});
