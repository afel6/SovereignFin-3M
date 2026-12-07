// What the address asks for: the whole app, or the knowledge graph alone (?view=graph) for the finance Console's
// Knowledge graph frame, in the Console's theme (?theme=light|dark, anything else dark).
import { FROM_DISK, type Mode } from '@/lib/source';

export type ViewTheme = 'light' | 'dark';

export interface PageView {
  graphOnly: boolean;
  theme: ViewTheme;
}

const GRAPH_VIEW = 'graph';
const LIGHT: ViewTheme = 'light';

/** Reads `view` and `theme` from a query string such as location.search. */
export function readView(search: string): PageView {
  const params = new URLSearchParams(search);
  return { graphOnly: params.get('view') === GRAPH_VIEW, theme: params.get('theme') === LIGHT ? LIGHT : 'dark' };
}

/** The Console beside this page: the file next to the app's folder on disk, /finance on the live server, otherwise
 * the GitHub Pages copy one folder up (the Console's own appPage() makes the same choice the other way). */
export function consolePage(protocol: string, mode: Mode): string {
  if (protocol === FROM_DISK) return '../../finance-preview/index.html';
  return mode === 'live' ? '/finance' : '../finance/';
}

/** The Console's Ask page about a company's ticker, or about all entities when there is none. */
export function consoleAsk(page: string, ticker: string | null): string {
  return ticker === null ? `${page}#/ask` : `${page}#/ask?c=${encodeURIComponent(ticker)}`;
}
