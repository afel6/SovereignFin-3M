// Reads theme colour tokens at run time, for drawing code (ECharts, WebGL, canvas) that cannot use CSS.
import { useEffect, useState } from 'react';

export type TokenName =
  | 'bg' | 'surface' | 'surface-2' | 'ink' | 'ink-2' | 'ink-3' | 'rule' | 'accent' | 'accent-soft'
  | 'risk' | 'risk-soft' | 'warn' | 'warn-soft' | 'ok' | 'ok-soft'
  | 'heat-0' | 'heat-1' | 'heat-2' | 'heat-3' | 'heat-4' | 'heat-5'
  | 'sec-1' | 'sec-2' | 'sec-3' | 'sec-4' | 'sec-5' | 'sec-6' | 'sec-7' | 'sec-8' | 'sec-9';

/** The token's computed value on `el` (the page root by default), e.g. "#B4232C". */
export function readToken(name: TokenName, el: Element = document.documentElement): string {
  return getComputedStyle(el).getPropertyValue(`--${name}`).trim();
}

const DARK_QUERY = '(prefers-color-scheme: dark)';

/** A counter that changes whenever the theme may have changed (toggle or system setting), to re-read tokens. */
export function useThemeVersion(): number {
  const [version, setVersion] = useState(0);
  useEffect(() => {
    const bump = () => setVersion((v) => v + 1);
    const observer = new MutationObserver(bump);
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
    const mq = typeof window.matchMedia === 'function' ? window.matchMedia(DARK_QUERY) : null;
    mq?.addEventListener('change', bump);
    return () => { observer.disconnect(); mq?.removeEventListener('change', bump); };
  }, []);
  return version;
}
