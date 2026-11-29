// The flat graph: Sigma on the page theme, positions from layout2d, then a short ForceAtlas2 settle in a worker.
import { useEffect, useMemo, useRef, useState, type MutableRefObject } from 'react';
import Graph from 'graphology';
import forceAtlas2 from 'graphology-layout-forceatlas2';
import FA2Layout from 'graphology-layout-forceatlas2/worker';
import Sigma from 'sigma';
import type { EdgeDisplayData, NodeDisplayData } from 'sigma/types';
import { layout2d, neighbourIds, type GraphModel } from '@/lib/graph';
import { dur, useReducedMotion } from '@/lib/motion';
import { readToken, useThemeVersion } from '@/lib/tokens';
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

type Live = {
  labels: Set<string>; selected: string | null; accent: string; dim: string;
  hovered: string | null;
  /** The lit node and its neighbours; null when nothing is selected or hovered (nothing dims). */
  near: Set<string> | null;
};

/** How Sigma draws a node: labels only where allowed and lit; the selected node in the accent; dimmed when not lit. */
export function flatNode(id: string, data: Partial<NodeDisplayData>, live: Live): Partial<NodeDisplayData> {
  const off = live.near !== null && !live.near.has(id);
  return {
    ...data,
    label: !off && live.labels.has(id) ? data.label : null,
    color: id === live.selected ? live.accent : off ? live.dim : data.color,
    highlighted: id === live.selected,
    zIndex: off ? 0 : 1,
  };
}

/** A fact stays lit when it touches the lit node; the rest dim with the nodes they join. */
export function flatEdge(ends: readonly [string, string], data: Partial<EdgeDisplayData>, live: Live): Partial<EdgeDisplayData> {
  const lit = live.near === null || ends.includes(litNode(live.hovered, live.selected) ?? '');
  return lit ? data : { ...data, color: live.dim, zIndex: 0 };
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

export function GraphFlat(props: ViewProps) {
  const { model, selected, onSelect } = props;
  const host = useRef<HTMLDivElement>(null);
  const sigma = useRef<Sigma | null>(null);
  const live = useRef<Live>({ labels: new Set<string>(), selected: null, accent: '', dim: '', hovered: null, near: null });
  const pick = useRef(onSelect);
  const reduced = useReducedMotion();
  const theme = useThemeVersion();
  const [failed, setFailed] = useState(false);
  const key = useMemo(() => structureKey(model), [model]);
  const latest = useRef(props);
  const firstBuild = useRef(true);

  useEffect(() => {
    pick.current = onSelect;
    latest.current = props;
    const hovered = live.current.hovered;
    live.current = {
      labels: new Set(model.nodes.filter((n) => n.labelOn).map((n) => n.id)),
      selected,
      accent: readToken('accent'),
      dim: readToken('rule'),
      hovered,
      near: nearOf(model, { hovered, selected }),
    };
    sigma.current?.refresh();
  });

  useEffect(() => {
    const el = host.current;
    if (!el) return;
    const run: Running = { sigma: null, stopSettle: (): void => undefined };
    const create = (): void => {
      try {
        const fromThreeD = firstBuild.current;
        firstBuild.current = false;
        Object.assign(run, createSigma(el, latest.current, { live, pick, reduced, fromThreeD }));
        sigma.current = run.sigma;
      } catch {
        setFailed(true);
      }
      // Drawn either way: the canvas view stands in when Sigma cannot draw.
      latest.current.onReady?.();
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
  }, [key, theme, reduced]);

  if (failed) return <GraphCanvas {...props} />;
  return <div ref={host} role="img" aria-label="Knowledge graph, flat view" style={{ width: '100%', height: props.height }} />;
}
