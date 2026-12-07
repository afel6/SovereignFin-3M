import { useCallback, useEffect, useMemo, useRef, useState, useSyncExternalStore, type ReactElement, type RefObject } from 'react';
import * as Tabs from '@radix-ui/react-tabs';
import { motion } from 'motion/react';
import { Toaster } from 'sonner';
import { AppContext, type AppState, type TabId } from '@/app/context';
import { ModeBanner, POSTGRES_DOWN_PANELS } from '@/app/ModeBanner';
import { applyTheme, nextTheme, readTheme, type Theme } from '@/app/theme';
import { TabBoundary } from '@/components/TabBoundary';
import { CompanyDrawer } from '@/components/CompanyDrawer';
import { Button } from '@/components/ui/button';
import { durS, EASE, EntranceScope, SHIFT_PX, useReducedMotion } from '@/lib/motion';
import { probeHealth, SNAPSHOT, type Probe } from '@/lib/source';
import Agent from '@/tabs/Agent';
import Data from '@/tabs/Data';
import Evidence from '@/tabs/Evidence';
import Graph from '@/tabs/Graph';
import RedFlags from '@/tabs/RedFlags';

const TABS: { id: TabId; label: string }[] = [
  { id: 'flags', label: 'Red flags' },
  { id: 'data', label: 'Data' },
  { id: 'agent', label: 'Agent' },
  { id: 'graph', label: 'Knowledge graph' },
  { id: 'evidence', label: 'Evidence' },
];
const NARROW_QUERY = '(max-width: 759px)';
const OFFLINE: Probe = { mode: 'recorded', health: null };
const SAVE_BLOCKED = 'Your browser blocks saving the theme; it lasts for this visit.';
const TOAST_MS = 4000;
const TOAST_VISIBLE = 3;

interface Current { id: TabId; dir: 1 | -1 }
interface DrawerTarget { ticker: string; opener: HTMLElement | null }

function tabFromHash(): TabId {
  const id = window.location.hash.slice(1);
  return TABS.find((t) => t.id === id)?.id ?? 'flags';
}

function labelOf(id: TabId): string {
  return TABS.find((t) => t.id === id)?.label ?? id;
}

function indexOfTab(id: TabId): number {
  return TABS.findIndex((t) => t.id === id);
}

function subscribeNarrow(onChange: () => void): () => void {
  const mq = window.matchMedia(NARROW_QUERY);
  mq.addEventListener('change', onChange);
  return () => mq.removeEventListener('change', onChange);
}

function useNarrow(): boolean {
  return useSyncExternalStore(subscribeNarrow, () => window.matchMedia(NARROW_QUERY).matches, () => false);
}

/** A page opened from disk or served by GitHub Pages has no server behind it, so it shows the snapshot at once. */
const NO_SERVER_PROTOCOL = 'file:';
const NO_SERVER_HOST_END = '.github.io';
function hasNoServer(): boolean {
  const { protocol, hostname } = window.location;
  return protocol === NO_SERVER_PROTOCOL || hostname.endsWith(NO_SERVER_HOST_END);
}

/** Asks the page's own address for /health once; a reply that lands after cleanup is ignored. */
function useProbe(): Probe | null {
  const [probe, setProbe] = useState<Probe | null>(() => (hasNoServer() ? OFFLINE : null));
  useEffect(() => {
    if (hasNoServer()) return undefined;
    let live = true;
    probeHealth().then(
      (p) => { if (live) setProbe(p); },
      () => { if (live) setProbe(OFFLINE); },
    );
    return () => { live = false; };
  }, []);
  return probe;
}

function useCurrentTab(): [Current, (id: TabId) => void] {
  const [current, setCurrent] = useState<Current>({ id: tabFromHash(), dir: 1 });
  useEffect(() => {
    const onHash = () => setCurrent((c) => {
      const id = tabFromHash();
      return id === c.id ? c : { id, dir: indexOfTab(id) > indexOfTab(c.id) ? 1 : -1 };
    });
    window.addEventListener('hashchange', onHash);
    return () => window.removeEventListener('hashchange', onHash);
  }, []);
  const showTab = useCallback((id: TabId) => { window.location.hash = id; }, []);
  return [current, showTab];
}

interface HeaderProps { probe: Probe | null; tab: TabId; theme: Theme; saved: boolean; onTheme: () => void }

/** Scrolls the strip so the chosen tab is in view: on a phone the five tabs run past the strip's edge. The strip
 * appears only once the mode is known (`shown`), so a direct load to a later tab scrolls it in then, and again once
 * the web fonts have loaded, since they widen the tabs. */
function useActiveTabInView(tab: TabId, reduced: boolean, shown: boolean): RefObject<HTMLDivElement | null> {
  const list = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let live = true;
    const show = (): void => {
      if (!live) return;
      const active = list.current?.querySelector<HTMLElement>('[role=tab][aria-selected=true]');
      active?.scrollIntoView?.({ block: 'nearest', inline: 'nearest', behavior: reduced ? 'auto' : 'smooth' });
    };
    show();
    // A browser without FontFaceSet has no document.fonts; its ready promise resolves even when a font fails to load.
    void document.fonts?.ready.then(show);
    return () => { live = false; };
  }, [tab, reduced, shown]);
  return list;
}

function Header({ probe, tab, theme, saved, onTheme }: HeaderProps) {
  const reduced = useReducedMotion();
  const list = useActiveTabInView(tab, reduced, probe !== null);
  return (
    <header>
      <div className="brand">Sovereign<span>Fin</span></div>
      {probe ? (
        <Tabs.List aria-label="Sections" ref={list}>
          {TABS.map((t) => (
            <Tabs.Trigger key={t.id} value={t.id} className="relative cursor-pointer border-0 bg-transparent">
              {t.label}
              {tab === t.id && (
                <motion.span
                  layoutId="tab-underline"
                  className="absolute inset-x-3 -bottom-px h-0.5 bg-primary"
                  transition={{ duration: durS('base', reduced), ease: EASE.move }}
                />
              )}
            </Tabs.Trigger>
          ))}
        </Tabs.List>
      ) : <div style={{ flex: 1 }} />}
      {probe && <ModeBadge probe={probe} />}
      <Button type="button" onClick={onTheme} title={saved ? undefined : SAVE_BLOCKED}>Theme: {theme}</Button>
    </header>
  );
}

function ModeBadge({ probe }: { probe: Probe }) {
  const recorded = probe.mode === 'recorded';
  return (
    <span
      className="mode"
      data-testid="mode-badge"
      title={recorded
        ? 'Every value on this page is read from the snapshot saved inside it.'
        : 'This page asks the local server on this machine for its data and answers.'}
    >
      {recorded ? 'Recorded snapshot' : `Live: ${window.location.host}`}
    </span>
  );
}

function Panels({ current, visitedGraph, visitedAgent }: { current: Current; visitedGraph: boolean; visitedAgent: boolean }) {
  const reduced = useReducedMotion();
  const x = current.dir * SHIFT_PX;
  const enter = {
    initial: { opacity: 0, x },
    animate: { opacity: 1, x: 0, transition: { duration: durS('base', reduced), ease: EASE.out } },
  };
  const body: Record<Exclude<TabId, 'graph' | 'agent'>, ReactElement> = {
    flags: <RedFlags />, data: <Data />, evidence: <Evidence />,
  };
  return (
    <main>
      {(Object.keys(body) as (keyof typeof body)[]).map((id) => (
        <Tabs.Content key={id} value={id} className="tab">
          <TabBoundary name={labelOf(id)}>
            <EntranceScope name={id}><motion.div {...enter}>{body[id]}</motion.div></EntranceScope>
          </TabBoundary>
        </Tabs.Content>
      ))}
      <Tabs.Content value="agent" className="tab" forceMount hidden={current.id !== 'agent'}>
        {visitedAgent && (
          <TabBoundary name={labelOf('agent')}><motion.div {...enter}><Agent /></motion.div></TabBoundary>
        )}
      </Tabs.Content>
      <Tabs.Content value="graph" className="tab" forceMount hidden={current.id !== 'graph'}>
        {visitedGraph && (
          <TabBoundary name={labelOf('graph')}>
            <motion.div {...enter}><Graph active={current.id === 'graph'} /></motion.div>
          </TabBoundary>
        )}
      </Tabs.Content>
    </main>
  );
}

const SNAPSHOT_MADE = `generated ${SNAPSHOT.generated_at} from code ${SNAPSHOT.code_version}`;
const VERIFIED = 'Numbers marked ✓ are recomputed by python verify.py.';

/** Where the numbers on screen come from: live (in part from the snapshot while Postgres is down), or the snapshot. */
function sourceLine(probe: Probe | null): string {
  if (probe?.mode !== 'live') return `Snapshot ${SNAPSHOT_MADE}.`;
  return probe.health?.components.postgres === 'down'
    ? `Live from the local server on this machine, but Postgres is down: ${POSTGRES_DOWN_PANELS} the snapshot ${SNAPSHOT_MADE}.`
    : 'Live data from the local server on this machine.';
}

function Footer({ probe }: { probe: Probe | null }) {
  return (
    <footer>
      <p className="note">{`${sourceLine(probe)} ${VERIFIED}`}</p>
    </footer>
  );
}

export function App() {
  const probe = useProbe();
  const narrow = useNarrow();
  const [current, showTab] = useCurrentTab();
  const [theme, setTheme] = useState<Theme>(readTheme);
  const [saved, setSaved] = useState(true);
  const [drawer, setDrawer] = useState<DrawerTarget | null>(null);
  const [prefill, setPrefill] = useState<AppState['agentPrefill']>(null);
  const [visitedGraph, setVisitedGraph] = useState(current.id === 'graph');
  const [visitedAgent, setVisitedAgent] = useState(current.id === 'agent');

  useEffect(() => { setSaved(applyTheme(theme)); }, [theme]);
  useEffect(() => { if (current.id === 'graph') setVisitedGraph(true); }, [current.id]);
  useEffect(() => { if (current.id === 'agent') setVisitedAgent(true); }, [current.id]);

  const openCompany = useCallback(
    (ticker: string, opener?: HTMLElement | null) => setDrawer({ ticker, opener: opener ?? null }),
    [],
  );
  const askAgent = useCallback((question: string) => {
    setPrefill((p) => ({ question, seq: (p?.seq ?? 0) + 1 }));
    showTab('agent');
  }, [showTab]);
  const value = useMemo<AppState>(() => ({
    mode: probe?.mode ?? 'recorded', health: probe?.health ?? null, openCompany, askAgent, showTab, agentPrefill: prefill,
  }), [probe, openCompany, askAgent, showTab, prefill]);

  return (
    <AppContext.Provider value={value}>
      <div className="app">
        <Tabs.Root value={current.id} onValueChange={(v) => showTab(v as TabId)}>
          <Header probe={probe} tab={current.id} theme={theme} saved={saved} onTheme={() => setTheme(nextTheme(theme))} />
          {probe ? (
            <>
              <ModeBanner mode={probe.mode} health={probe.health} />
              <Panels current={current} visitedGraph={visitedGraph} visitedAgent={visitedAgent} />
            </>
          ) : <main><p className="note">Checking for a server at this page's address…</p></main>}
        </Tabs.Root>
        <Footer probe={probe} />
      </div>
      <CompanyDrawer ticker={drawer?.ticker ?? null} opener={drawer?.opener ?? null} onClose={() => setDrawer(null)} />
      <Toaster position={narrow ? 'bottom-center' : 'bottom-right'} visibleToasts={TOAST_VISIBLE} duration={TOAST_MS} />
    </AppContext.Provider>
  );
}
