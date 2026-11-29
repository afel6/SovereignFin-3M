// The 3D graph: three.js through 3d-force-graph, on a dark stage. Loaded only when the 3D view shows.
import { useEffect, useRef, type MutableRefObject, type RefObject } from 'react';
import ForceGraph3D, { type ForceGraph3DInstance } from '3d-force-graph';
import SpriteText from 'three-spritetext';
import { Vector2, type Object3D } from 'three';
import { OutputPass } from 'three/examples/jsm/postprocessing/OutputPass.js';
import { UnrealBloomPass } from 'three/examples/jsm/postprocessing/UnrealBloomPass.js';
import { neighbourIds, particleEdges, type GraphModel, type ViewNode } from '@/lib/graph';
import { dur, useReducedMotion } from '@/lib/motion';
import { useThemeVersion } from '@/lib/tokens';
import type { KgEdge, Relation } from '@/lib/types';
import { watchFps, type Drop, type FpsWatch } from './fpsFloor';
import { colorReader, litNode, type ViewProps } from './shared';

// Stronger settings wash the dense centre of a company neighbourhood out to white on the dark stage.
const BLOOM = { strength: 0.55, radius: 0.3, threshold: 0.45 } as const;
const PARTICLES = { count: 2, speed: 0.005, width: 1.6 } as const;
const ARROW_LENGTH = 3.5;
const WARMUP_TICKS = 60;
// A larger graph skips the up-front settle and finds its shape on screen.
const WARMUP_NODE_LIMIT = 300;
const COOLDOWN_MS = 4000;
const FIT_PADDING = 40;
const FLY_DISTANCE = 80;
const LABEL_HEIGHT = 4;
const LABEL_LIFT = 8;
const LATE_LINK_WIDTH = 1.5;
const LINK_OPACITY = 0.3;
const MAX_PIXEL_RATIO = 2;
const ORBIT_DEGREES = 40;
const ORBIT_MS = 2400;
const DEGREES_PER_SPEED_UNIT_PER_S = 6;
const ORBIT_SPEED = ORBIT_DEGREES / (ORBIT_MS / 1000) / DEGREES_PER_SPEED_UNIT_PER_S;
const INTERRUPTS = ['pointerdown', 'wheel', 'keydown'] as const;

type GNode = ViewNode & { x?: number; y?: number; z?: number };
type GLink = { source: string | GNode; target: string | GNode; relation: Relation };
type Rotor = { autoRotate: boolean; autoRotateSpeed: number };

const endId = (end: string | GNode): string => (typeof end === 'object' ? end.id : end);
const linkKey = (l: GLink): string => `${endId(l.source)}>${endId(l.target)}:${l.relation}`;
const edgeKey = (e: KgEdge): string => `${e.source}>${e.target}:${e.relation}`;

function tooltip(node: GNode): HTMLElement {
  const el = document.createElement('div');
  el.textContent = `${node.label} (${node.type})`;
  return el;
}

function applyPause(g: ForceGraph3DInstance, fps: FpsWatch, run: boolean): void {
  if (run) g.resumeAnimation(); else g.pauseAnimation();
  // Frames are sampled only while the graph draws: a paused or hidden graph never reads as slow.
  fps.run(run);
}

/** Turns the camera 40 degrees round the graph; the first pointer, wheel or key stops it. Returns the stop function. */
function startOrbit(g: ForceGraph3DInstance, el: HTMLElement): () => void {
  const rotor = g.controls() as Rotor;
  rotor.autoRotateSpeed = ORBIT_SPEED;
  rotor.autoRotate = true;
  const stop = (): void => {
    rotor.autoRotate = false;
    clearTimeout(timer);
    for (const type of INTERRUPTS) (type === 'keydown' ? window : el).removeEventListener(type, stop);
  };
  const timer = setTimeout(stop, ORBIT_MS);
  for (const type of INTERRUPTS) (type === 'keydown' ? window : el).addEventListener(type, stop);
  return stop;
}

function flyTo(g: ForceGraph3DInstance, node: GNode, ms: number): void {
  const [x, y, z] = [node.x ?? 0, node.y ?? 0, node.z ?? 0];
  const len = Math.hypot(x, y, z);
  const k = len > 0 ? 1 + FLY_DISTANCE / len : 1;
  const to = len > 0 ? { x: x * k, y: y * k, z: z * k } : { x: 0, y: 0, z: FLY_DISTANCE };
  g.cameraPosition(to, { x, y, z }, ms);
}

type Live = {
  onSelect: (id: string) => void; onHover: (id: string | null) => void; onDrop: (d: Drop) => void;
  reduced: boolean; active: boolean; height: number;
};
type Stage = { g: ForceGraph3DInstance; bloom: UnrealBloomPass; fps: FpsWatch; destroy: () => void };
type ModelArgs = Pick<ViewProps, 'model' | 'selected' | 'showAll' | 'sectors'> & { reduced: boolean; particlesOff: boolean };
type PaintArgs = { model: GraphModel; sectors: readonly string[]; selected: string | null; hovered: string | null };

/** A node's colour in 3D: its own, or `dim` while a node is lit (`near` holds it and its neighbours) and this one is
 * not among them. */
export function node3dColor(id: string, own: string, dim: string, near: ReadonlySet<string> | null): string {
  return near !== null && !near.has(id) ? dim : own;
}

/** A fact's colour in 3D: its own while nothing is lit or while it touches the lit node, else `dim`. */
export function link3dColor(ends: readonly [string, string], own: string, dim: string, lit: string | null): string {
  return lit === null || ends.includes(lit) ? own : dim;
}

/** Colours nodes and links; with a node selected or hovered, everything outside it and its neighbours dims at once.
 * Only the colour accessors change, so the layout is not reheated. */
function paint(g: ForceGraph3DInstance, el: HTMLElement, p: PaintArgs): void {
  const colors = colorReader(el);
  const lit = litNode(p.hovered, p.selected);
  const near = lit === null ? null : neighbourIds(p.model, lit);
  const dim = colors.token('rule');
  g.nodeColor((n) => node3dColor((n as GNode).id, colors.node(n as GNode, p.sectors), dim, near))
    .linkColor((l) => {
      const link = l as GLink;
      return link3dColor([endId(link.source), endId(link.target)], colors.relation(link.relation), dim, lit);
    });
}

function configure(g: ForceGraph3DInstance, el: HTMLElement, height: number): void {
  // A transparent clear lets the stage's night-ink CSS background show; a WebGL clear colour comes out lighter
  // than the token once the bloom composer has run.
  g.showNavInfo(false).backgroundColor('rgba(0,0,0,0)').width(el.clientWidth || window.innerWidth).height(height)
    .linkDirectionalArrowLength(ARROW_LENGTH).linkOpacity(LINK_OPACITY)
    .nodeLabel((n) => tooltip(n as GNode)).cooldownTime(COOLDOWN_MS);
  g.renderer().setPixelRatio(Math.min(window.devicePixelRatio || 1, MAX_PIXEL_RATIO));
}

function addBloom(g: ForceGraph3DInstance, el: HTMLElement, height: number): UnrealBloomPass {
  const pass = new UnrealBloomPass(new Vector2(el.clientWidth || 1, height), BLOOM.strength, BLOOM.radius, BLOOM.threshold);
  // OutputPass converts the composer's linear result to sRGB, so the stage keeps its night-ink colour.
  g.postProcessingComposer().addPass(pass);
  g.postProcessingComposer().addPass(new OutputPass());
  return pass;
}

/** Wires the intro orbit and node clicks; returns the function that stops the orbit. */
function wireInteraction(g: ForceGraph3DInstance, el: HTMLElement, live: MutableRefObject<Live>): () => void {
  let introDone = false;
  let stopOrbit = (): void => undefined;
  g.onEngineStop(() => {
    if (introDone) return;
    introDone = true;
    g.zoomToFit(dur('camera', live.current.reduced), FIT_PADDING);
    if (!live.current.reduced) stopOrbit = startOrbit(g, el);
  });
  g.onNodeClick((n) => {
    live.current.onSelect((n as GNode).id);
    flyTo(g, n as GNode, dur('camera', live.current.reduced));
  });
  g.onNodeHover((n) => live.current.onHover(n === null ? null : (n as GNode).id));
  return () => stopOrbit();
}

function createStage(el: HTMLDivElement, live: MutableRefObject<Live>, hidden: MutableRefObject<boolean>): Stage {
  const g = new ForceGraph3D(el, { controlType: 'orbit' });
  configure(g, el, live.current.height);
  const bloom = addBloom(g, el, live.current.height);
  const stopOrbit = wireInteraction(g, el, live);
  const fps = watchFps((d) => live.current.onDrop(d));
  const resize = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(() => { if (el.clientWidth > 0) g.width(el.clientWidth); });
  resize?.observe(el);
  const onVisible = (): void => { hidden.current = document.hidden; applyPause(g, fps, live.current.active && !hidden.current); };
  document.addEventListener('visibilitychange', onVisible);
  // The graph reports no hover end when the pointer leaves the canvas itself, so the stage ends it.
  const onLeave = (): void => live.current.onHover(null);
  el.addEventListener('pointerleave', onLeave);
  hidden.current = document.hidden;
  applyPause(g, fps, live.current.active && !hidden.current);
  const destroy = (): void => {
    fps.stop();
    document.removeEventListener('visibilitychange', onVisible);
    el.removeEventListener('pointerleave', onLeave);
    resize?.disconnect();
    stopOrbit();
    g._destructor();
  };
  return { g, bloom, fps, destroy };
}

function labelObject(node: GNode, color: string): Object3D {
  if (!node.labelOn) return null as unknown as Object3D;
  const sprite = new SpriteText(node.label, LABEL_HEIGHT, color);
  sprite.position.y = LABEL_LIFT;
  return sprite;
}

/** Pushes the model into the graph, keeping each node's position; returns the nodes now shown. */
function applyModel(g: ForceGraph3DInstance, el: HTMLElement, p: ModelArgs, known: Map<string, GNode>): Map<string, GNode> {
  const { model, selected, showAll, reduced, particlesOff } = p;
  const next = new Map<string, GNode>();
  for (const n of model.nodes) next.set(n.id, Object.assign(known.get(n.id) ?? {}, n));
  const particles = new Set(reduced || particlesOff ? [] : particleEdges(model, selected, showAll).map(edgeKey));
  const labelColor = colorReader(el).token('ink');
  const links: GLink[] = model.edges.map((e) => ({ source: e.source, target: e.target, relation: e.relation }));
  // Show-all draws thin lines without arrow cones: thousands of cone and cylinder meshes stall the page.
  g.linkDirectionalArrowLength(showAll ? 0 : ARROW_LENGTH)
    .linkWidth((l) => (!showAll && (l as GLink).relation === 'pays_late_to' ? LATE_LINK_WIDTH : 0))
    .linkDirectionalParticles((l) => (particles.has(linkKey(l as GLink)) ? PARTICLES.count : 0))
    .linkDirectionalParticleSpeed(PARTICLES.speed).linkDirectionalParticleWidth(PARTICLES.width)
    .nodeThreeObject((n) => labelObject(n as GNode, labelColor))
    .nodeThreeObjectExtend(true)
    .warmupTicks(model.nodes.length <= WARMUP_NODE_LIMIT ? WARMUP_TICKS : 0)
    .graphData({ nodes: [...next.values()], links });
  return next;
}

/** Applies a step of the fps floor to the running graph at once, without a new layout: bloom off, link particles off,
 * or pixel ratio 1. Returns the steps taken, for the next model to keep. */
function dropOne(stage: Stage | null, taken: ReadonlySet<Drop>, d: Drop): ReadonlySet<Drop> {
  if (stage) {
    if (d === 'bloom') stage.bloom.enabled = false;
    if (d === 'particles') stage.g.linkDirectionalParticles(0);
    if (d === 'pixelRatio') stage.g.renderer().setPixelRatio(1);
  }
  return new Set([...taken, d]);
}

type StageRefs = { made: MutableRefObject<Stage | null>; hidden: MutableRefObject<boolean>; nodes: MutableRefObject<Map<string, GNode>> };

/** Makes the stage once, on mount, and tears it down on unmount; `onReady` is called once it is made. */
function useStage(stage: RefObject<HTMLDivElement | null>, live: MutableRefObject<Live>, onReady: (() => void) | undefined): StageRefs {
  const made = useRef<Stage | null>(null);
  const hidden = useRef(false);
  const nodes = useRef(new Map<string, GNode>());
  const ready = useRef(onReady);
  ready.current = onReady;
  useEffect(() => {
    const el = stage.current;
    if (!el) return;
    const stageNow = createStage(el, live, hidden);
    made.current = stageNow;
    ready.current?.();
    const known = nodes.current;
    return () => {
      stageNow.destroy();
      made.current = null;
      known.clear();
    };
  }, [stage, live]);
  return { made, hidden, nodes };
}

export default function Graph3D({ model, selected, showAll, sectors, height, onSelect, active, positions, onReady }: ViewProps) {
  const stage = useRef<HTMLDivElement>(null);
  const hovered = useRef<string | null>(null);
  const painted = useRef<PaintArgs>({ model, sectors, selected, hovered: null });
  const dropped = useRef<ReadonlySet<Drop>>(new Set());
  const reduced = useReducedMotion();
  const theme = useThemeVersion();
  const live = useRef<Live>({ onSelect, onHover: () => undefined, onDrop: () => undefined, reduced, active, height });
  const { made, hidden, nodes } = useStage(stage, live, onReady);
  const onDrop = (d: Drop): void => { dropped.current = dropOne(made.current, dropped.current, d); };
  const onHover = (id: string | null): void => {
    hovered.current = id;
    painted.current = { ...painted.current, hovered: id };
    if (made.current && stage.current) paint(made.current.g, stage.current, painted.current);
  };
  live.current = { onSelect, onHover, onDrop, reduced, active, height };

  useEffect(() => { made.current?.g.height(height); }, [made, height]);
  useEffect(() => { if (made.current) applyPause(made.current.g, made.current.fps, active && !hidden.current); }, [made, hidden, active]);
  useEffect(() => {
    if (made.current) made.current.bloom.enabled = !showAll && !dropped.current.has('bloom');
  }, [made, showAll]);

  useEffect(() => {
    const g = made.current?.g;
    const el = stage.current;
    if (!g || !el) return;
    const particlesOff = dropped.current.has('particles');
    nodes.current = applyModel(g, el, { model, selected, showAll, sectors, reduced, particlesOff }, nodes.current);
    painted.current = { model, sectors, selected, hovered: hovered.current };
    paint(g, el, painted.current);
    if (positions) positions.current = nodes.current;
  }, [made, nodes, model, selected, showAll, sectors, reduced, theme, positions]);

  return <div ref={stage} className="kg-stage" role="img" aria-label="Knowledge graph, drawn in 3D" style={{ width: '100%', height }} />;
}
