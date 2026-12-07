// The knowledge graph alone, for the finance Console's Knowledge graph frame: no header, tabs, mode badge, theme
// button, snapshot banner or footer; the Console's colours and type in the theme the address names, never saved; its
// ask controls open the Console's Ask page, in that theme, in the top window. The data mode (probe, snapshot
// fallback) is the app's.
import { useCallback, useLayoutEffect, useMemo, useState } from 'react';
import { Toaster } from 'sonner';
import { AppContext, type AppState } from '@/app/context';
import { useProbe } from '@/app/probe';
import { consoleAsk, consolePage, type ViewTheme } from '@/app/view';
import { CompanyDrawer } from '@/components/CompanyDrawer';
import { TabBoundary } from '@/components/TabBoundary';
import Graph from '@/tabs/Graph';

interface DrawerTarget { ticker: string; opener: HTMLElement | null }

/** The view has no tabs and no Agent tab: its ask controls are links (consoleAsk), so these are never called. */
const NO_TAB = (): void => undefined;

/** Marks the page root for the view's tokens and theme while the view is shown; nothing is saved. */
function useViewRoot(theme: ViewTheme): void {
  useLayoutEffect(() => {
    const root = document.documentElement;
    root.dataset.view = 'graph';
    root.dataset.theme = theme;
    return () => {
      delete root.dataset.view;
      delete root.dataset.theme;
    };
  }, [theme]);
}

export function GraphView({ theme }: { theme: ViewTheme }) {
  useViewRoot(theme);
  const probe = useProbe();
  const [drawer, setDrawer] = useState<DrawerTarget | null>(null);
  const openCompany = useCallback(
    (ticker: string, opener?: HTMLElement | null) => setDrawer({ ticker, opener: opener ?? null }),
    [],
  );
  const value = useMemo<AppState>(() => {
    const mode = probe?.mode ?? 'recorded';
    const page = consolePage(window.location.protocol, mode);
    return {
      mode, health: probe?.health ?? null, openCompany, askAgent: NO_TAB, showTab: NO_TAB, agentPrefill: null,
      consoleAsk: (ticker) => consoleAsk(page, ticker, theme),
    };
  }, [probe, openCompany, theme]);

  return (
    <AppContext.Provider value={value}>
      <main className="gv">
        {probe ? (
          <TabBoundary name="Knowledge graph"><Graph active fill /></TabBoundary>
        ) : <p className="note">Checking for a server at this page's address…</p>}
      </main>
      <CompanyDrawer ticker={drawer?.ticker ?? null} opener={drawer?.opener ?? null} onClose={() => setDrawer(null)} />
      <Toaster position="bottom-right" />
    </AppContext.Provider>
  );
}
