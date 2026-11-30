import { useMemo } from 'react';
import type { Tokens } from '@/lib/charts';
import { readToken, useThemeVersion, type TokenName } from '@/lib/tokens';

const NAMES: TokenName[] = [
  'bg', 'surface', 'surface-2', 'ink', 'ink-2', 'ink-3', 'rule', 'accent', 'accent-soft',
  'risk', 'risk-soft', 'warn', 'warn-soft', 'ok', 'ok-soft',
  'heat-0', 'heat-1', 'heat-2', 'heat-3', 'heat-4', 'heat-5',
  'sec-1', 'sec-2', 'sec-3', 'sec-4', 'sec-5', 'sec-6', 'sec-7', 'sec-8', 'sec-9',
];

/** The colour tokens as a map, read again whenever the theme changes. */
export function useTokens(): Tokens {
  const version = useThemeVersion();
  // version only signals that the theme changed; the tokens are read from the page.
  return useMemo(() => Object.fromEntries(NAMES.map((n) => [n, readToken(n)])) as Tokens, [version]);
}
