// The flat graph: Sigma on the page theme, positions from layout2d, then a short ForceAtlas2 settle in a worker.
import { useEffect, useMemo, useRef, useState, type MutableRefObject, type RefObject } from 'react';
import Graph from 'graphology';
import forceAtlas2 from 'graphology-layout-forceatlas2';
import FA2Layout from 'graphology-layout-forceatlas2/worker';
import Sigma from 'sigma';
import type { EdgeDisplayData, NodeDisplayData } from 'sigma/types';
import { layout2d, neighbourIds, type GraphModel } from '@/lib/graph';
import { dur, useReducedMotion } from '@/lib/motion';
import { readToken, useThemeVersion, type TokenName } from '@/lib/tokens';
import GraphCanvas from './GraphCanvas';
import { colorReader, litNode, type ViewProps } from './shared';

const SPACE = { width: 1000, height: 700 } as const;
const SETTLE_MS = 2000;
const CAMERA_RATIO = 0.5;
const NODE_SIZE = { company: 7, vendor: 4, sector: 8 } as const;
const LATE_EDGE_SIZE = 2.5;

/** Changes only when the set of nodes and links changes, not when labels or the selection do. */
function structureKey(model: GraphModel): string {
  return `${model.nodes.map((n) => n.id).join('\u0000')}|${model.edges.map((e) => `${e.source}>${e.target}:${e.relation}`).join('\u0000')}`;
}

/** True when a container is big enough for Sigma to draw in. */
export function isDrawable(width: number, height: number): boolean {
  return width > 0 && height > 0;
}

type XY = { x: number; y: number };
const isXY = (v: { x?: number; y?: number } | undefined): v is XY => v !== undefined && Number.isFinite(v.x) && Number.isFinite(v.y);

/** False when every position is the same point: there is no shape to keep. */
function hasShape(at: Map<string, XY>): boolean {
  const [first] = at.values();
  return first !== undefined && [...at.values()].some((p) => p.x !== first.x || p.y !== first.y);
}

/** The 3D layout's x and y when it holds every node, so the flat view keeps the shape just seen in 3D; else null. */
function seededPositions(p: ViewProps): Map<string, XY> | null {
  const seen = p.positions?.current;
  if (!seen) return null;
  const out = new Map<string, XY>();
  for (const n of p.model.nodes) {
    const at = seen.get(n.id);
    if (!isXY(at)) return null;
    out.set(n.id, { x: at.x, y: at.y });
  }
  return hasShape(out) ? out : null;
}

function buildSigmaGraph(p: ViewProps, el: HTMLElement, seed: Map<string, XY> | null): Graph {
  const pos = seed ?? layout2d(p.model, SPACE.width, SPACE.height);
  const g = new Graph({ type: 'undirected', multi: false });
  const colors = colorReader(el);
  for (const n of p.model.nodes) {
    const at = pos.get(n.id) ?? { x: 0, y: 0 };
    g.addNode(n.id, { x: at.x, y: at.y, size: NODE_SIZE[n.type], label: n.label, color: colors.node(n, p.sectors) });
  }
  for (const e of p.model.edges) {
    if (e.source === e.target || !g.hasNode(e.source) || !g.hasNode(e.target)) continue;
    // A pair that also pays late keeps the late look whichever fact is listed first.
    if (e.relation !== 'pays_late_to' && g.hasEdge(e.source, e.target) && g.getEdgeAttribute(e.source, e.target, 'size') === LATE_EDGE_SIZE) continue;
    const late = e.relation === 'pays_late_to';
    g.mergeEdge(e.source, e.target, { color: colors.relation(e.relation), size: late ? LATE_EDGE_SIZE : 1 });
  }
  return g;
}

function settle(g: Graph): () => void {
  try {
    const layout = new FA2Layout(g, { settings: forceAtlas2.inferSettings(g) });
    layout.start();
    const timer = setTimeout(() => layout.stop(), SETTLE_MS);
    return () => { clearTimeout(timer); layout.kill(); };
  } catch {
    // A blocked worker leaves the positions layout2d already gave.
    return () => undefined;
  }
}

/** The flat view's colours from the theme tokens. It draws on --surface (its own background and the panel's): labels in
 * --ink, fact labels in --ink-2, and each label's plate and the hovered node's backdrop in --surface, all at AA contrast
 * in both themes. */
export interface FlatColors { accent: string; dim: string; label: string; edgeLabel: string; backdrop: string }

export function flatColors(token: (name: TokenName) => string): FlatColors {
  return { accent: token('accent'), dim: token('rule'), label: token('ink'), edgeLabel: token('ink-2'), backdrop: token('surface') };
}

type Live = {
  labels: Set<string>; selected: string | null;
  hovered: string | null;
  /** The lit node and its neighbours; null when nothing is selected or hovered (nothing dims). */
  near: Set<string> | null;
  colors: FlatColors;
};

/** How Sigma draws a node: labels where allowed and lit, and on the hovered node; each label on a plate of the stage
 * colour, so the facts behind it do not cut its glyphs; the selected node in the accent; dimmed when not lit. */
export function flatNode(id: string, data: Partial<NodeDisplayData>, live: Live): Partial<NodeDisplayData> {
  const off = live.near !== null && !live.near.has(id);
  const named = id === live.hovered || (!off && live.labels.has(id));
  return {
    ...data,
    label: named ? data.label : null,
    labelColor: live.colors.label,
    labelBackgroundColor: live.colors.backdrop,
    backdropColor: live.colors.backdrop,
    color: id === live.selected ? live.colors.accent : off ? live.colors.dim : data.color,
    highlighted: id === live.selected,
    zIndex: off ? 0 : 1,
  };
}

/** A fact stays lit when it touches the lit node; the rest dim with the nodes they join. */
export function flatEdge(ends: readonly [string, string], data: Partial<EdgeDisplayData>, live: Live): Partial<EdgeDisplayData> {
  const lit = live.near === null || ends.includes(litNode(live.hovered, live.selected) ?? '');
  const labelled = { ...data, labelColor: live.colors.edgeLabel };
  return lit ? labelled : { ...labelled, color: live.colors.dim, zIndex: 0 };
}

function nearOf(model: GraphModel, live: Pick<Live, 'hovered' | 'selected'>): Set<string> | null {
  const lit = litNode(live.hovered, live.selected);
  return lit === null ? null : neighbourIds(model, lit);
}
type Running = { sigma: Sigma | null; stopSettle: () => void };

/** Starts the camera on the selected node, so a switch from 3D keeps the person's place. */
function centreOn(s: Sigma, id: string | null): void {
  const at = id === null ? undefined : s.getNodeDisplayData(id);
  if (at) s.getCamera().setState({ x: at.x, y: at.y });
}

type Wiring = { live: MutableRefObject<Live>; pick: MutableRefObject<(id: string) => void>; reduced: boolean; fromThreeD: boolean };

/** Builds the Sigma view in `el` and starts the settle; throws when the browser cannot draw it. Only the first build
 * after a switch from 3D (`fromThreeD`) takes the 3D layout and starts on the selected node; a later graph lays
 * itself out. */
function createSigma(el: HTMLElement, p: ViewProps, { live, pick, reduced, fromThreeD }: Wiring): { sigma: Sigma; stopSettle: () => void } {
  const seed = fromThreeD ? seededPositions(p) : null;
  live.current = { ...live.current, hovered: null, near: nearOf(p.model, { hovered: null, selected: live.current.selected }) };
  const g = buildSigmaGraph(p, el, seed);
  const s = new Sigma(g, el, {
    // Node and edge sizes in screen pixels: sized in graph units, a small or collapsed layout (a two-node
    // neighbourhood after the settle, the 3D layout's smaller extent) drew nodes that filled the view.
    settings: { allowInvalidContainer: true, itemSizesReference: 'screen' },
    nodeReducer: (id, data) => flatNode(id, data, live.current),
    edgeReducer: (edge, data) => flatEdge(g.extremities(edge), data, live.current),
  });
  const hover = (node: string | null): void => {
    live.current = { ...live.current, hovered: node, near: nearOf(p.model, { hovered: node, selected: live.current.selected }) };
    s.refresh();
  };
  s.on('enterNode', ({ node }) => hover(node));
  s.on('leaveNode', () => hover(null));
  if (seed) centreOn(s, p.selected);
  s.on('clickNode', ({ node }) => {
    pick.current(node);
    const at = s.getNodeDisplayData(node);
    if (at) void s.getCamera().animate({ x: at.x, y: at.y, ratio: CAMERA_RATIO }, { duration: dur('slow', reduced), easing: 'cubicInOut' });
  });
  // Positions seeded from the 3D layout keep that shape: no settle moves them.
  return { sigma: s, stopSettle: reduced || seed !== null ? () => undefined : settle(g) };
}

const NO_LIVE: Live = {
  labels: new Set<string>(), selected: null, hovered: null, near: null,
  colors: { accent: '', dim: '', label: '', edgeLabel: '', backdrop: '' },
};

type Refs = { live: MutableRefObject<Live>; pick: MutableRefObject<(id: string) => void>; latest: MutableRefObject<ViewProps> };

/** Keeps what the reducers read in step with the props and the theme tokens on every render, then redraws. */
function useLive(props: ViewProps, sigma: MutableRefObject<Sigma | null>): Refs {
  const live = useRef<Live>(NO_LIVE);
  const pick = useRef(props.onSelect);
  const latest = useRef(props);
  useEffect(() => {
    pick.current = props.onSelect;
    latest.current = props;
    const { hovered } = live.current;
    live.current = {
      labels: new Set(props.model.nodes.filter((n) => n.labelOn).map((n) => n.id)),
      selected: props.selected,
      hovered,
      near: nearOf(props.model, { hovered, selected: props.selected }),
      colors: flatColors((name) => readToken(name)),
    };
    sigma.current?.refresh();
  });
  return { live, pick, latest };
}

/** Builds Sigma in `host` once it has a size, again when the graph's structure, the theme or reduced motion change;
 * returns true when Sigma could not be built (the canvas view stands in). */
function useSigma(host: RefObject<HTMLDivElement | null>, sigma: MutableRefObject<Sigma | null>, refs: Refs, key: string, theme: number): boolean {
  const reduced = useReducedMotion();
  const [failed, setFailed] = useState(false);
  const firstBuild = useRef(true);
  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const run: Running = { sigma: null, stopSettle: (): void => undefined };
    const create = (): void => {
      try {
        const fromThreeD = firstBuild.current;
        firstBuild.current = false;
        Object.assign(run, createSigma(el, refs.latest.current, { live: refs.live, pick: refs.pick, reduced, fromThreeD }));
        sigma.current = run.sigma;
      } catch {
        setFailed(true);
      }
      // Drawn either way: the canvas view stands in when Sigma cannot draw.
      refs.latest.current.onReady?.();
    };
    // Sigma refuses a container with no size, so it starts on the first size that has one.
    const watcher = new ResizeObserver((entries) => {
      const box = entries[entries.length - 1]?.contentRect;
      if (!box || !isDrawable(box.width, box.height)) return;
      if (run.sigma) run.sigma.resize();
      else create();
    });
    watcher.observe(el);
    return () => { watcher.disconnect(); run.stopSettle(); run.sigma?.kill(); sigma.current = null; };
    // Props reach Sigma through the refs, so only these rebuild it.
  }, [key, theme, reduced]);
  return failed;
}

export function GraphFlat(props: ViewProps) {
  const host = useRef<HTMLDivElement>(null);
  const sigma = useRef<Sigma | null>(null);
  const refs = useLive(props, sigma);
  const theme = useThemeVersion();
  const key = useMemo(() => structureKey(props.model), [props.model]);
  const failed = useSigma(host, sigma, refs, key, theme);
  if (failed) return <GraphCanvas {...props} />;
  return (
    <div ref={host} role="img" aria-label="Knowledge graph, flat view" style={{ width: '100%', height: props.height, background: 'var(--surface)' }} />
  );
}
