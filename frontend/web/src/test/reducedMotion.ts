import { vi } from 'vitest';

/** Makes the page report prefers-reduced-motion: reduce for this test (undone by vi.unstubAllGlobals in setup.ts). */
export function reduceMotion(): void {
  vi.stubGlobal('matchMedia', (q: string) => ({
    matches: q === '(prefers-reduced-motion: reduce)', media: q,
    addEventListener: () => undefined, removeEventListener: () => undefined,
  }));
}
