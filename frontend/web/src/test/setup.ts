// Test environment: jest-dom matchers plus the browser APIs jsdom lacks.
import '@testing-library/jest-dom/vitest';
import { cleanup, configure } from '@testing-library/react';
import { afterEach, vi } from 'vitest';

// findBy and waitFor wait for the event itself; the limit only catches a hang, so a busy machine cannot fail a test.
const ASYNC_LIMIT_MS = 30_000;
configure({ asyncUtilTimeout: ASYNC_LIMIT_MS });

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  if (typeof window !== 'undefined') window.location.hash = '';
});

// Stand-ins for the browser APIs jsdom lacks. A test file in the node environment (a build script's) has no DOM.
function installBrowserStandIns(): void {
  if (typeof window.matchMedia !== 'function') {
    window.matchMedia = (query: string): MediaQueryList => ({
      matches: false,
      media: query,
      onchange: null,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      addListener: () => undefined,
      removeListener: () => undefined,
      dispatchEvent: () => false,
    });
  }
  if (typeof globalThis.ResizeObserver !== 'function') {
    globalThis.ResizeObserver = class {
      observe(): void {}
      unobserve(): void {}
      disconnect(): void {}
    };
  }
  // jsdom has no canvas drawing context: return null quietly, as a browser without the API would.
  HTMLCanvasElement.prototype.getContext = (() => null) as unknown as HTMLCanvasElement['getContext'];
  if (!Element.prototype.scrollIntoView) Element.prototype.scrollIntoView = () => undefined;
}

if (typeof window !== 'undefined') installBrowserStandIns();

// NumberFlow's custom element needs browser APIs jsdom lacks; tests see the final value as text.
vi.mock('@number-flow/react', async () => {
  const { createElement } = await import('react');
  return {
    default: ({ value, format, locales }: { value: number; format?: Intl.NumberFormatOptions; locales?: string }) =>
      createElement('span', { 'aria-hidden': 'true' }, new Intl.NumberFormat(locales ?? 'en-US', format).format(value)),
  };
});
