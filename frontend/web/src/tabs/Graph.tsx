// The knowledge-graph tab: one company's neighbourhood (or every fact), with the facts of the selected node beside it.
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { motion } from 'motion/react';
import { useShape } from '@/app/useShape';
import { kgProvenance, Panel } from '@/components/Panel';
import { SourceNote } from '@/components/SourceNote';
import { buildGraph, defaultFocus, DEFAULT_RELATIONS, NARROW_PX, pickView, RELATIONS, type GraphFilter, type GraphModel, type GraphView } from '@/lib/graph';
import { durS, useReducedMotion } from '@/lib/motion';
import { hasWebGL } from '@/lib/webgl';
import type { KgNode, KgShape, Relation } from '@/lib/types';
import FactsPanel from './graph/FactsPanel';
import GraphCanvas from './graph/GraphCanvas';
import GraphToolbar from './graph/GraphToolbar';
import type { ViewProps } from './graph/shared';

// Both heavy views load on demand: three.js only for 3D, sigma only for the flat view.
const Graph3D = lazy(() => import('./graph/Graph3D'));
const GraphFlat = lazy(() => import('./graph/GraphFlat').then((m) => ({ default: m.GraphFlat })));

const FULL_HEIGHT = 560;
const MINI_HEIGHT = 300;

function useWidth(): number {
  const [width, setWidth] = useState(() => window.innerWidth);
  useEffect(() => {
    const on = (): void => setWidth(window.innerWidth);
    window.addEventListener('resize', on);
    return () => window.removeEventListener('resize', on);
  }, []);
  return width;
}

/** The height of the box the drawing fills, as the browser lays it out (null until it has measured it). */
function useRoomHeight(): [(el: HTMLDivElement | null) => (() => void) | undefined, number | null] {
  const [height, setHeight] = useState<number | null>(null);
  const room = useCallback((el: HTMLDivElement | null) => {
    if (el === null || typeof ResizeObserver === 'undefined') return undefined;
    const watcher = new ResizeObserver((entries) => {
      const box = entries[0]?.contentRect.height ?? 0;
      if (box > 0) setHeight(Math.floor(box));
    });
    watcher.observe(el);
    return () => watcher.disconnect();
  }, []);
  return [room, height];
}

type Switchable = '3d' | 'flat';
const LAYER = { position: 'absolute', inset: 0 } as const;

type LayerState = {
  mounted: readonly Switchable[]; leaving: Switchable | null; drawn: ReadonlySet<Switchable>;
  faded: () => void; ready: (v: Switchable) => void;
};

/** The views shown so far stay mounted: a switch crossfades them and keeps the selection. The view fading out stays
 * drawn in full until the incoming one has drawn its first frame, then the two crossfade; a hidden 3D view then
 * pauses, and resumes before it fades back in. */
function useLayers(view: Switchable, reduced: boolean): LayerState {
  const [last, setLast] = useState(view);
  const [mounted, setMounted] = useState<readonly Switchable[]>([view]);
  const [leaving, setLeaving] = useState<Switchable | null>(null);
  const [drawn, setDrawn] = useState<ReadonlySet<Switchable>>(() => new Set());
  if (view !== last) {
    setLast(view);
    // Under reduced motion the switch is instant: nothing fades, so the hidden view pauses at once.
    setLeaving(reduced ? null : last);
    if (!mounted.includes(view)) setMounted([...mounted, view]);
  }
  const ready = (v: Switchable): void => setDrawn((d) => (d.has(v) ? d : new Set([...d, v])));
  return { mounted, leaving, drawn, faded: () => setLeaving(null), ready };
}

/** A layer's opacity: the shown view once it has drawn (the first view at once), the leaving view until then. */
function layerOpacity(v: Switchable, view: Switchable, first: Switchable, s: LayerState, reduced: boolean): number {
  const incomingDrawn = reduced || view === first || s.drawn.has(view);
  if (v === view) return incomingDrawn ? 1 : 0;
  return s.leaving === v && !incomingDrawn ? 1 : 0;
}

function Layers({ view, props }: { view: Switchable; props: ViewProps }) {
  const reduced = useReducedMotion();
  const layers = useLayers(view, reduced);
  const { mounted, leaving, faded, ready } = layers;
  const [first] = useState(view);
  return (
    <div style={{ position: 'relative', height: props.height }}>
      {mounted.map((v) => {
        const shown = v === view;
        const layerProps = { ...props, active: props.active && (shown || leaving === v), onReady: () => ready(v) };
        const opacity = layerOpacity(v, view, first, layers, reduced);
        return (
          <motion.div
            key={v} data-view={v} style={{ ...LAYER, pointerEvents: shown ? 'auto' : 'none' }}
            inert={!shown} aria-hidden={shown ? undefined : true}
            initial={v === first ? false : { opacity: 0 }} animate={{ opacity }}
            transition={{ duration: durS('base', reduced) }}
            onAnimationComplete={() => { if (!shown && leaving === v && opacity === 0) faded(); }}
          >
            <Suspense fallback={<p className="note">Loading the graph.</p>}>
              {v === 'flat' ? <GraphFlat {...layerProps} /> : <Graph3D {...layerProps} />}
            </Suspense>
          </motion.div>
        );
      })}
    </div>
  );
}

/** The phone height under 760 px wide; otherwise the measured room when there is one, else the full height. */
function drawingHeight(width: number, room: number | null): number {
  if (width < NARROW_PX) return MINI_HEIGHT;
  return room ?? FULL_HEIGHT;
}

function Drawing({ view, props }: { view: GraphView; props: ViewProps }) {
  if (view === 'canvas') return <GraphCanvas {...props} />;
  return <Layers view={view} props={props} />;
}

function toggled(list: readonly Relation[], r: Relation): Relation[] {
  return RELATIONS.filter((x) => (x === r ? !list.includes(x) : list.includes(x)));
}

function sectorsOf(kg: KgShape | null): string[] {
  const set = new Set<string>();
  for (const n of kg?.nodes ?? []) if (n.type === 'company' && n.sector) set.add(n.sector);
  return [...set].sort();
}

type HandlerArgs = {
  filter: GraphFilter; model: GraphModel; view: GraphView;
  patch: (next: Partial<GraphFilter>) => void;
  setSelected: (id: string) => void;
  setChoice: (c: '3d' | 'flat') => void;
};

function toolbarHandlers({ filter, model, view, patch, setSelected, setChoice }: HandlerArgs) {
  return {
    onFocus: (id: string): void => { patch({ focus: id }); setSelected(id); },
    onSector: (sector: string | null): void => patch({ sector }),
    onToggleRelation: (r: Relation): void => patch({ relations: toggled(filter.relations, r) }),
    onShowAll: (): void => patch({ showAll: !filter.showAll }),
    onToggleView: (): void => setChoice(view === '3d' ? 'flat' : '3d'),
    onFind: (n: KgNode): void => {
      if (!model.nodes.some((m) => m.id === n.id)) patch({ focus: n.id });
      setSelected(n.id);
    },
  };
}

/** `fill`: the drawing takes the height the page leaves it (the graph-only view), from 760 px wide; below, the panels
 * stack at the phone height as in the whole app. */
export default function Graph({ active, fill = false }: { active: boolean; fill?: boolean }) {
  const shape = useShape('kg');
  const reduced = useReducedMotion();
  const width = useWidth();
  const [room, roomHeight] = useRoomHeight();
  const [choice, setChoice] = useState<'3d' | 'flat' | null>(null);
  const [filter, setFilter] = useState<GraphFilter>({ focus: null, sector: null, relations: DEFAULT_RELATIONS, showAll: false });
  const [selected, setSelected] = useState<string | null>(null);
  const positions = useRef<ReadonlyMap<string, { x?: number; y?: number }>>(new Map());
  const kg = shape?.data ?? null;
  const focusId = useMemo(() => (kg === null ? '' : filter.focus ?? defaultFocus(kg)), [kg, filter.focus]);
  const model = useMemo(() => (kg === null ? null : buildGraph(kg, filter, selected)), [kg, filter, selected]);
  const sectors = useMemo(() => sectorsOf(kg), [kg]);
  if (shape === null || kg === null || model === null) return <p className="note" role="status">Loading the knowledge graph.</p>;

  const webgl = hasWebGL();
  const { view, note } = pickView({ webgl, width, reducedMotion: reduced, choice });
  const shownNode: KgNode | null = kg.nodes.find((n) => n.id === (selected ?? focusId)) ?? null;
  // The drawing is one node's neighbourhood, or under Show all the most connected nodes of the whole graph.
  const centre = kg.nodes.find((n) => n.id === focusId)?.label ?? 'the graph';
  const drawingTitle = filter.showAll ? 'Facts across the graph' : `Facts around ${centre}`;
  const patch = (next: Partial<GraphFilter>): void => setFilter((f) => ({ ...f, ...next }));
  const props: ViewProps = {
    model, selected, showAll: filter.showAll, sectors, onSelect: setSelected, active, positions,
    height: drawingHeight(width, fill ? roomHeight : null),
  };

  const prov = kgProvenance(shape.origin);
  return (
    <div className={fill ? 'kg-fill' : undefined}>
      <SourceNote sourced={shape} />
      <GraphToolbar
        kg={kg} filter={filter} focusId={focusId} model={model} sectors={sectors} webgl={webgl} viewIsFlat={view === 'flat'} note={note}
        {...toolbarHandlers({ filter, model, view, patch, setSelected, setChoice })}
      />
      <div className="grid-12">
        <Panel title={drawingTitle} {...prov} className="span-8">
          {fill ? <div ref={room} className="kg-room"><Drawing view={view} props={props} /></div> : <Drawing view={view} props={props} />}
        </Panel>
        <Panel title="Selected node" {...prov} className="span-4">
          <FactsPanel kg={kg} node={shownNode} />
        </Panel>
      </div>
    </div>
  );
}
