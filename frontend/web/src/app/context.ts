// What every tab can reach: the data mode, the live health reply, and the page-wide actions.
import { createContext, useContext } from 'react';
import type { HealthReply } from '@/lib/types';
import type { Mode } from '@/lib/source';

export type TabId = 'flags' | 'data' | 'agent' | 'graph' | 'evidence';

export interface AppState {
  /** "live" only after GET /health on this origin answered with the health reply; otherwise "recorded". */
  mode: Mode;
  /** The live health reply, or null in recorded mode. */
  health: HealthReply | null;
  /** Opens the company drawer; focus returns to `opener` when it closes. */
  openCompany: (ticker: string, opener?: HTMLElement | null) => void;
  /** Switches to the Agent tab with `question` filled in (live: in the box, not sent; recorded: matched or noted). */
  askAgent: (question: string) => void;
  /** Switches tab (also sets the URL hash). */
  showTab: (tab: TabId) => void;
  /** The question last handed to askAgent, with a counter so the same question twice still lands. */
  agentPrefill: { question: string; seq: number } | null;
  /** In the graph-only view, the address of the finance Console's Ask page about a ticker (null: about all
   * entities), which the ask controls open in the top window; null in the whole app, where they use askAgent. */
  consoleAsk: ((ticker: string | null) => string) | null;
}

export const AppContext = createContext<AppState | null>(null);

export function useApp(): AppState {
  const state = useContext(AppContext);
  if (state === null) throw new Error('useApp needs the AppContext provider');
  return state;
}
