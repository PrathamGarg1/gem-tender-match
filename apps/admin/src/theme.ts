import { colorsFor, radius, spacing, type ColorTokens } from '@onbusiness/design-tokens';

function kebab(name: string): string {
  return name.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`);
}

/** Expose the shared tokens as CSS custom properties (CSSOM, so the strict CSP still applies). */
export function applyTheme(root: HTMLElement = document.documentElement): () => void {
  const query = window.matchMedia?.('(prefers-color-scheme: dark)');
  const apply = () => {
    const colors: ColorTokens = colorsFor(query?.matches ? 'dark' : 'light');
    for (const [name, value] of Object.entries(colors)) {
      root.style.setProperty(`--color-${kebab(name)}`, value);
    }
    for (const [name, value] of Object.entries(spacing)) {
      root.style.setProperty(`--space-${name}`, `${value}px`);
    }
    for (const [name, value] of Object.entries(radius)) {
      root.style.setProperty(`--radius-${name}`, `${value}px`);
    }
  };
  apply();
  query?.addEventListener?.('change', apply);
  return () => query?.removeEventListener?.('change', apply);
}
