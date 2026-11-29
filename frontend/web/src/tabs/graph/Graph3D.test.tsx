import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

type Accessor = (item: unknown) => unknown;

const fg = vi.hoisted(() => ({
  graphs: [] as {
    calls: Map<string, unknown[][]>;
    pixelRatios: number[];
  }[],
  blooms: [] as { enabled: boolean }[],
  onDrop: null as ((d: 'bloom' | 'particles' | 'pixelRatio') => void) | null,
}));

vi.mock('3d-force-graph', () => {
  // Every setter the view calls records its arguments and returns the graph, as 3d-force-graph's chain does.
  const CHAIN = [
    'showNavInfo', 'backgroundColor', 'width', 'height', 'linkDirectionalArrowLength', 'linkOpacity', 'nodeLabel',
    'cooldownTime', 'onEngineStop', 'onNodeClick', 'onNodeHover', 'zoomToFit', 'cameraPosition', 'pauseAnimation',
    'resumeAnimation', '_destructor', 'linkWidth', 'linkDirectionalParticles', 'linkDirectionalParticleSpeed',
    'linkDirectionalParticleWidth', 'nodeThreeObject', 'nodeThreeObjectExtend', 'warmupTicks', 'graphData',
    'nodeColor', 'linkColor',
  ];
  return {
    default: class {
      calls = new Map<string, unknown[][]>();
      pixelRatios: number[] = [];
      constructor() {
        for (const name of CHAIN) {
          (this as unknown as Record<string, unknown>)[name] = (...args: unknown[]) => {
            this.calls.set(name, [...(this.calls.get(name) ?? []), args]);
            return this;
          };
        }
        fg.graphs.push(this);
      }
      renderer() { return { setPixelRatio: (r: number) => { this.pixelRatios.push(r); } }; }
      postProcessingComposer() { return { addPass: () => undefined }; }
      controls() { return { autoRotate: false, autoRotateSpeed: 0 }; }
    },
  };
});
vi.mock('three-spritetext', () => ({ default: class { position = { y: 0 }; } }));
vi.mock('three/examples/jsm/postprocessing/OutputPass.js', () => ({ OutputPass: class {} }));
vi.mock('three/examples/jsm/postprocessing/UnrealBloomPass.js', () => ({
  UnrealBloomPass: class { enabled = true; constructor() { fg.blooms.push(this); } },
}));
vi.mock('./fpsFloor', () => ({
  watchFps: (onDrop: (d: 'bloom' | 'particles' | 'pixelRatio') => void) => {
    fg.onDrop = onDrop;
    return { run: () => undefined, stop: () => undefined };
  },
}));

import { buildGraph, defaultFocus, neighbourIds, RELATIONS, type GraphModel } from '@/lib/graph';
import { SNAPSHOT } from '@/lib/source';
import Graph3D, { link3dColor, node3dColor } from './Graph3D';

const kg = SNAPSHOT.kg;
const focus = defaultFocus(kg);
const model = buildGraph(kg, { focus, sector: null, relations: RELATIONS, showAll: false }, null);
const props = { model, selected: null, showAll: false, sectors: [], height: 400, onSelect: vi.fn(), active: true };
/** The token every dimmed item takes: getComputedStyle is stubbed so each token reads as its own name. */
const DIM = '--rule';

const graph = () => fg.graphs[0];
const lastArg = (name: string): unknown => graph().calls.get(name)?.at(-1)?.[0];
const links = () => (lastArg('graphData') as { links: unknown[] }).links;
const nodes = () => (lastArg('graphData') as { nodes: { id: string }[] }).nodes;
/** Particles on each link: the setter takes a number for every link or an accessor per link. */
const particlesPerLink = (): unknown[] => {
  const set = lastArg('linkDirectionalParticles');
  return links().map((l) => (typeof set === 'function' ? (set as Accessor)(l) : set));
};
const nodeColors = (): Map<string, unknown> => new Map(nodes().map((n) => [n.id, (lastArg('nodeColor') as Accessor)(n)]));
const hover = (id: string | null) => act(() => {
  (lastArg('onNodeHover') as Accessor)(id === null ? null : nodes().find((n) => n.id === id));
});

/** A node whose neighbourhood leaves part of the model out, so dimming shows. */
function partNode(m: GraphModel): string {
  const id = m.nodes.find((n) => neighbourIds(m, n.id).size < m.nodes.length)?.id;
  if (id === undefined) throw new Error('every node neighbours every other one');
  return id;
}

beforeEach(() => {
  fg.graphs = [];
  fg.blooms = [];
  fg.onDrop = null;
});
afterEach(() => { vi.restoreAllMocks(); });

describe('3D colours', () => {
  it('dims a node outside the lit neighbourhood and keeps the rest, nothing while nothing is lit', () => {
    expect(node3dColor('a', 'own', 'dim', null)).toBe('own');
    expect(node3dColor('a', 'own', 'dim', new Set(['b']))).toBe('dim');
    expect(node3dColor('a', 'own', 'dim', new Set(['a', 'b']))).toBe('own');
  });

  it('keeps a fact that touches the lit node and dims the others', () => {
    expect(link3dColor(['a', 'b'], 'own', 'dim', null)).toBe('own');
    expect(link3dColor(['a', 'b'], 'own', 'dim', 'b')).toBe('own');
    expect(link3dColor(['a', 'b'], 'own', 'dim', 'c')).toBe('dim');
  });
});

describe('Graph3D dimming', () => {
  beforeEach(() => {
    vi.spyOn(window, 'getComputedStyle').mockImplementation(
      () => ({ getPropertyValue: (name: string) => name }) as unknown as CSSStyleDeclaration,
    );
  });

  it('dims every node outside the selected node and its neighbours', () => {
    const picked = partNode(model);
    render(<Graph3D {...props} selected={picked} />);
    const near = neighbourIds(model, picked);
    for (const [id, color] of nodeColors()) expect(color === DIM, id).toBe(!near.has(id));
  });

  it('lights the hovered node instead while hovered, and dims nothing once the pointer leaves the stage', () => {
    const hovered = partNode(model);
    render(<Graph3D {...props} />);
    expect([...nodeColors().values()]).not.toContain(DIM);
    hover(hovered);
    const near = neighbourIds(model, hovered);
    for (const [id, color] of nodeColors()) expect(color === DIM, id).toBe(!near.has(id));
    fireEvent.pointerLeave(screen.getByRole('img', { name: 'Knowledge graph, drawn in 3D' }));
    expect([...nodeColors().values()]).not.toContain(DIM);
  });
});

describe('Graph3D fps floor', () => {
  it('drops bloom, then the link particles, then the pixel ratio, on the running graph without a new layout', () => {
    vi.stubGlobal('devicePixelRatio', 2);
    render(<Graph3D {...props} />);
    const pushes = graph().calls.get('graphData')!.length;
    expect(fg.blooms[0].enabled).toBe(true);
    expect(particlesPerLink().some((n) => n !== 0)).toBe(true);
    act(() => fg.onDrop!('bloom'));
    expect(fg.blooms[0].enabled).toBe(false);
    act(() => fg.onDrop!('particles'));
    expect(particlesPerLink().every((n) => n === 0)).toBe(true);
    expect(graph().pixelRatios.at(-1)).toBe(2);
    act(() => fg.onDrop!('pixelRatio'));
    expect(graph().pixelRatios.at(-1)).toBe(1);
    expect(graph().calls.get('graphData')!.length).toBe(pushes);
  });

  it('keeps the dropped steps when a new model arrives or show-all is turned on and off', () => {
    const view = render(<Graph3D {...props} />);
    act(() => { fg.onDrop!('bloom'); fg.onDrop!('particles'); });
    const other = buildGraph(kg, { focus: partNode(model), sector: null, relations: RELATIONS, showAll: false }, null);
    view.rerender(<Graph3D {...props} model={other} />);
    expect(particlesPerLink().every((n) => n === 0)).toBe(true);
    view.rerender(<Graph3D {...props} model={other} showAll />);
    view.rerender(<Graph3D {...props} model={other} />);
    expect(fg.blooms[0].enabled).toBe(false);
  });
});
