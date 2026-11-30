// Knowledge-graph view model: which nodes and facts the graph shows, and a deterministic 2D layout.
import Graph from 'graphology';
import forceAtlas2 from 'graphology-layout-forceatlas2';
import type { KgEdge, KgNode, KgShape, NodeType, Relation } from '@/lib/types';

export type GraphView = '3d' | 'flat' | 'canvas';
export const NARROW_PX = 760;
export const NODE_CAP = 800;
export const LABEL_CAP = 30;
export const PARTICLE_LINK_CAP = 120;
export const NOTE = {
  noWebgl: '3D needs WebGL; showing 2D.',
  narrow: 'On a narrow screen the graph shows in 2D.',
  reduced: 'Reduced motion is on, so the graph shows in 2D.',
} as const;

const DEFAULT_SEARCH_LIMIT = 20;
const LAYOUT_PAD = 24;
const LAYOUT_RADIUS_SHARE = 0.35;
const LAYOUT_ITERATION_BUDGET = 12_000;
const LAYOUT_MIN_ITERATIONS = 8;
const LAYOUT_MAX_ITERATIONS = 200;
const BARNES_HUT_FROM = 100;
const GOLDEN_FRACTION = 0.618033988749895;

export function pickView(o: {
  webgl: boolean;
  width: number;
  reducedMotion: boolean;
  choice: '3d' | 'flat' | null;
}): { view: GraphView; note: string | null } {
  if (!o.webgl) return { view: 'canvas', note: NOTE.noWebgl };
  if (o.choice === 'flat') return { view: 'flat', note: null };
  if (o.choice === '3d') return { view: '3d', note: null };
  if (o.width < NARROW_PX) return { view: 'flat', note: NOTE.narrow };
  if (o.reducedMotion) return { view: 'flat', note: NOTE.reduced };
  return { view: '3d', note: null };
}

export const RELATIONS: readonly Relation[] = ['supplied_by', 'pays_late_to', 'shares_vendor_with', 'operates_in_sector'];
// A company's neighbourhood opens without shares_vendor_with: those company-to-company facts would join every
// neighbour to every other and hide the company's own vendors. Its legend chip turns them on.
export const DEFAULT_RELATIONS: readonly Relation[] = RELATIONS.filter((r) => r !== 'shares_vendor_with');

export interface GraphFilter { focus: string | null; sector: string | null; relations: readonly Relation[]; showAll: boolean }
export interface ViewNode extends KgNode { degree: number; labelOn: boolean; late: boolean }
export interface GraphModel { nodes: ViewNode[]; edges: KgEdge[]; totalNodes: number; totalEdges: number; capped: boolean }

const byCode = (a: string, b: string): number => (a < b ? -1 : a > b ? 1 : 0);

function degreeMap(kg: KgShape): Map<string, number> {
  const deg = new Map<string, number>();
  for (const e of kg.edges) {
    deg.set(e.source, (deg.get(e.source) ?? 0) + 1);
    if (e.target !== e.source) deg.set(e.target, (deg.get(e.target) ?? 0) + 1);
  }
  return deg;
}

/** The company with the most facts (ties: the smaller id). */
export function defaultFocus(kg: KgShape): string {
  const deg = degreeMap(kg);
  let best: KgNode | null = null;
  for (const n of kg.nodes) {
    if (n.type !== 'company') continue;
    const d = deg.get(n.id) ?? 0;
    const bd = best ? (deg.get(best.id) ?? 0) : -1;
    if (d > bd || (d === bd && best !== null && byCode(n.id, best.id) < 0)) best = n;
  }
  return best ? best.id : '';
}

function pool(kg: KgShape, f: GraphFilter, focus: string | null, edges: KgEdge[]): Set<string> {
  const known = new Set(kg.nodes.map((n) => n.id));
  const sectorOk = (n: KgNode): boolean => f.sector === null || n.type !== 'company' || n.sector === f.sector || n.id === focus;
  const ids = new Set<string>();
  if (f.showAll) {
    for (const n of kg.nodes) if (sectorOk(n)) ids.add(n.id);
    return ids;
  }
  if (focus === null || !known.has(focus)) return ids;
  const byId = new Map(kg.nodes.map((n) => [n.id, n]));
  ids.add(focus);
  for (const e of edges) {
    const other = e.source === focus ? e.target : e.target === focus ? e.source : null;
    const node = other === null ? undefined : byId.get(other);
    if (node && sectorOk(node)) ids.add(node.id);
  }
  return ids;
}

function capIds(ids: Set<string>, deg: Map<string, number>, keep: (string | null)[]): Set<string> {
  if (ids.size <= NODE_CAP) return ids;
  const forced = keep.filter((id): id is string => id !== null && ids.has(id));
  const forcedSet = new Set(forced);
  const rest = [...ids].filter((id) => !forcedSet.has(id));
  rest.sort((a, b) => (deg.get(b) ?? 0) - (deg.get(a) ?? 0) || byCode(a, b));
  return new Set([...forcedSet, ...rest.slice(0, Math.max(0, NODE_CAP - forcedSet.size))]);
}

function pickLabels(nodes: KgNode[], edges: KgEdge[], selected: string | null, focus: string | null, deg: Map<string, number>): Set<string> {
  const ids = new Set(nodes.map((n) => n.id));
  const wanted = new Set<string>();
  if (focus !== null && ids.has(focus)) wanted.add(focus);
  if (selected !== null && ids.has(selected)) {
    wanted.add(selected);
    for (const e of edges) if (e.relation === 'pays_late_to' && e.source === selected) wanted.add(e.target);
  }
  const rest = [...wanted].filter((id) => id !== selected);
  rest.sort((a, b) => (deg.get(b) ?? 0) - (deg.get(a) ?? 0) || byCode(a, b));
  const ordered = selected !== null && wanted.has(selected) ? [selected, ...rest] : rest;
  return new Set(ordered.slice(0, LABEL_CAP));
}

export function buildGraph(kg: KgShape, filter: GraphFilter, selected: string | null): GraphModel {
  const deg = degreeMap(kg);
  const enabled = new Set<Relation>(filter.relations);
  const onEdges = kg.edges.filter((e) => enabled.has(e.relation));
  const focus = filter.focus === null && !filter.showAll ? defaultFocus(kg) : filter.focus;
  const all = pool(kg, filter, focus, onEdges);
  const ids = capIds(all, deg, [selected, focus]);
  const kept = kg.nodes.filter((n) => ids.has(n.id));
  const edges = onEdges.filter((e) => ids.has(e.source) && ids.has(e.target));
  const lateEnds = new Set<string>();
  for (const e of edges) if (e.relation === 'pays_late_to') { lateEnds.add(e.source); lateEnds.add(e.target); }
  const labels = pickLabels(kept, edges, selected, filter.showAll ? null : focus, deg);
  const nodes: ViewNode[] = kept.map((n) => ({ ...n, degree: deg.get(n.id) ?? 0, labelOn: labels.has(n.id), late: lateEnds.has(n.id) }));
  return { nodes, edges, totalNodes: kg.nodes.length, totalEdges: kg.edges.length, capped: all.size > NODE_CAP };
}

/** The links that carry moving particles: late payments and the selected node's links. */
export function particleEdges(model: GraphModel, selected: string | null, showAll: boolean): KgEdge[] {
  if (showAll) return [];
  const picked = model.edges.filter((e) => e.relation === 'pays_late_to' || (selected !== null && (e.source === selected || e.target === selected)));
  return picked.slice(0, PARTICLE_LINK_CAP);
}

/** The node and every node one shown fact away from it, in either direction: what stays lit when it is picked. */
export function neighbourIds(model: Pick<GraphModel, 'edges'>, id: string): Set<string> {
  const near = new Set([id]);
  for (const e of model.edges) {
    if (e.source === id) near.add(e.target);
    else if (e.target === id) near.add(e.source);
  }
  return near;
}

export interface Fact { relation: Relation; direction: 'out' | 'in'; other: KgNode; source_ref: string }

const END_TYPE: Record<Relation, [NodeType, NodeType]> = {
  supplied_by: ['company', 'vendor'], pays_late_to: ['company', 'vendor'],
  shares_vendor_with: ['company', 'company'], operates_in_sector: ['company', 'sector'],
};

const compareLabel = (a: KgNode, b: KgNode): number => a.label.localeCompare(b.label) || byCode(a.id, b.id);

/** Every fact that touches the node; an end with no node row is shown by its id. */
export function factsOf(kg: KgShape, nodeId: string): Fact[] {
  const byId = new Map(kg.nodes.map((n) => [n.id, n]));
  if (!byId.has(nodeId)) return [];
  const facts: Fact[] = [];
  for (const e of kg.edges) {
    if (e.source !== nodeId && e.target !== nodeId) continue;
    const out = e.source === nodeId;
    const id = out ? e.target : e.source;
    const other = byId.get(id) ?? { id, label: id, type: END_TYPE[e.relation][out ? 1 : 0] };
    facts.push({ relation: e.relation, direction: out ? 'out' : 'in', other, source_ref: e.source_ref });
  }
  return facts.sort((a, b) => RELATIONS.indexOf(a.relation) - RELATIONS.indexOf(b.relation) || compareLabel(a.other, b.other));
}

export function searchNodes(kg: KgShape, text: string, limit: number = DEFAULT_SEARCH_LIMIT): KgNode[] {
  if (text === '') return [];
  const needle = text.toLowerCase();
  return kg.nodes.filter((n) => n.label.toLowerCase().includes(needle)).sort(compareLabel).slice(0, limit);
}

function seededGraph(model: GraphModel, width: number, height: number): Graph {
  const g = new Graph({ type: 'undirected', multi: false });
  const n = model.nodes.length;
  const radius = Math.min(width, height) * LAYOUT_RADIUS_SHARE;
  model.nodes.forEach((node, i) => {
    const angle = (2 * Math.PI * i) / n;
    const r = radius * (0.5 + 0.5 * ((i * GOLDEN_FRACTION) % 1));
    g.addNode(node.id, { x: width / 2 + r * Math.cos(angle), y: height / 2 + r * Math.sin(angle) });
  });
  for (const e of model.edges) if (e.source !== e.target && g.hasNode(e.source) && g.hasNode(e.target)) g.mergeEdge(e.source, e.target);
  return g;
}

function fitInto(points: Map<string, { x: number; y: number }>, width: number, height: number): Map<string, { x: number; y: number }> {
  const pad = Math.min(LAYOUT_PAD, width / 2, height / 2);
  const xs = [...points.values()].map((p) => p.x);
  const ys = [...points.values()].map((p) => p.y);
  const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const sx = x1 > x0 ? (width - 2 * pad) / (x1 - x0) : Infinity;
  const sy = y1 > y0 ? (height - 2 * pad) / (y1 - y0) : Infinity;
  const scale = Number.isFinite(Math.min(sx, sy)) ? Math.min(sx, sy) : 0;
  const out = new Map<string, { x: number; y: number }>();
  for (const [id, p] of points) {
    out.set(id, { x: width / 2 + (p.x - (x0 + x1) / 2) * scale, y: height / 2 + (p.y - (y0 + y1) / 2) * scale });
  }
  return out;
}

/** Deterministic positions inside [0,width] x [0,height], from a seeded circle relaxed by a short ForceAtlas2 run. */
export function layout2d(model: GraphModel, width: number, height: number): Map<string, { x: number; y: number }> {
  const n = model.nodes.length;
  if (n === 0) return new Map();
  const w = Math.max(0, width);
  const h = Math.max(0, height);
  const g = seededGraph(model, w, h);
  const iterations = Math.max(LAYOUT_MIN_ITERATIONS, Math.min(LAYOUT_MAX_ITERATIONS, Math.round(LAYOUT_ITERATION_BUDGET / n)));
  forceAtlas2.assign(g, { iterations, settings: { ...forceAtlas2.inferSettings(n), barnesHutOptimize: n > BARNES_HUT_FROM } });
  const pts = new Map<string, { x: number; y: number }>();
  g.forEachNode((id, a) => {
    const ok = Number.isFinite(a.x) && Number.isFinite(a.y);
    pts.set(id, { x: ok ? (a.x as number) : w / 2, y: ok ? (a.y as number) : h / 2 });
  });
  return fitInto(pts, w, h);
}
