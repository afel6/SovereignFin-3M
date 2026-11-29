import { act, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const made = vi.hoisted(() => ({ graphs: [] as { getEdgeAttributes: (a: string, b: string) => Record<string, unknown> }[], opts: [] as Record<string, unknown>[], resize: 0, kill: 0, throwOnCreate: false,
  cameraStates: [] as { x: number; y: number }[], settles: 0,
  handlers: new Map<string, (e: { node: string }) => void>(),
  // The dim colour is the --rule token read from the page; jsdom has no stylesheet, so it reads as empty.
  dim: '' }));
vi.mock('sigma', () => ({
  default: class {
    g: { hasNode: (id: string) => boolean; getNodeAttribute: (id: string, name: string) => number };
    constructor(g: (typeof made.graphs)[number], _el: unknown, opts: Record<string, unknown>) {
      if (made.throwOnCreate) throw new Error('Sigma: Container has no width.');
      made.opts.push(opts);
      made.graphs.push(g);
      this.g = g as unknown as typeof this.g;
    }
    on(name: string, fn: (e: { node: string }) => void) { made.handlers.set(name, fn); return this; }
    getNodeDisplayData(id: string) {
      return this.g.hasNode(id) ? { x: this.g.getNodeAttribute(id, 'x'), y: this.g.getNodeAttribute(id, 'y') } : undefined;
    }
    getCamera() {
      return { animate: () => Promise.resolve(), setState: (st: { x: number; y: number }) => { made.cameraStates.push(st); } };
    }
    resize() { made.resize++; }
    refresh() { return undefined; }
    kill() { made.kill++; }
  },
}));
vi.mock('graphology-layout-forceatlas2/worker', () => ({
  default: class { start() { made.settles++; } stop() { return undefined; } kill() { return undefined; } },
}));

import { buildGraph, neighbourIds, RELATIONS } from '@/lib/graph';
import { FOCUS, KG as kg, RICH_MODEL as rich, viewProps } from '@/test/graphFixture';
import { flatColors, GraphFlat } from './GraphFlat';

const FS: unknown = await import('node:fs' as string);

type Report = (w: number, h: number) => void;
const watchers = { report: null as Report | null, disconnects: 0 };

class FakeObserver {
  constructor(cb: (entries: { contentRect: { width: number; height: number } }[]) => void) {
    watchers.report = (width, height) => cb([{ contentRect: { width, height } }]);
  }
  observe() { return undefined; }
  disconnect() { watchers.disconnects++; }
}

const model = buildGraph(kg, { focus: FOCUS, sector: null, relations: [], showAll: false }, null);
const props = viewProps(model);

beforeEach(() => {
  made.opts = []; made.graphs = []; made.resize = 0; made.kill = 0; made.throwOnCreate = false; made.handlers.clear();
  made.cameraStates = []; made.settles = 0;
  watchers.report = null; watchers.disconnects = 0;
  vi.stubGlobal('ResizeObserver', FakeObserver);
});
afterEach(() => { vi.unstubAllGlobals(); });

describe('GraphFlat sizing', () => {
  it('creates Sigma only once the container has a width and height', () => {
    render(<GraphFlat {...props} />);
    expect(made.opts).toHaveLength(0);
    watchers.report?.(0, 400);
    watchers.report?.(300, 0);
    expect(made.opts).toHaveLength(0);
    watchers.report?.(300, 400);
    expect(made.opts).toHaveLength(1);
    expect(made.opts[0]?.settings).toEqual({ allowInvalidContainer: true, itemSizesReference: 'screen' });
  });

  it('resizes instead of creating a second Sigma on later sizes', () => {
    render(<GraphFlat {...props} />);
    watchers.report?.(300, 400);
    watchers.report?.(500, 400);
    expect(made.opts).toHaveLength(1);
    expect(made.resize).toBe(1);
  });

  it('kills Sigma and disconnects the observer on unmount', () => {
    const { unmount } = render(<GraphFlat {...props} />);
    watchers.report?.(300, 400);
    unmount();
    expect(made.kill).toBe(1);
    expect(watchers.disconnects).toBe(1);
  });

  it('falls back to the canvas view when Sigma cannot be created', () => {
    made.throwOnCreate = true;
    const { container } = render(<GraphFlat {...props} />);
    act(() => watchers.report?.(300, 400));
    expect(container.querySelector('canvas')).not.toBeNull();
  });
});

describe('GraphFlat late edges', () => {
  const node = (id: string, type: 'company' | 'vendor') => ({ id, type, label: id, sector: null, degree: 1, labelOn: false, late: false }) as unknown as typeof model.nodes[number];
  const edge = (relation: 'supplied_by' | 'pays_late_to') => ({ source: 'c', target: 'v', relation, source_ref: 'x' });

  it('keeps the warn colour and late size when supplied_by is listed after pays_late_to', () => {
    document.documentElement.style.setProperty('--warn', '#aa5500');
    document.documentElement.style.setProperty('--ink-3', '#777777');
    const both = { ...model, nodes: [node('c', 'company'), node('v', 'vendor')], edges: [edge('pays_late_to'), edge('supplied_by')] };
    render(<GraphFlat {...props} model={both} />);
    watchers.report?.(300, 400);
    const attrs = made.graphs[0]!.getEdgeAttributes('c', 'v');
    document.documentElement.style.removeProperty('--warn');
    document.documentElement.style.removeProperty('--ink-3');
    expect(attrs).toMatchObject({ color: '#aa5500', size: 2.5 });
  });
});

describe('GraphFlat dimming', () => {
  type Reducer = (id: string, data: Record<string, unknown>) => Record<string, unknown>;

  it('dims every node outside the selected node and its neighbours, and lights the hovered one instead while hovered', () => {
    const selected = rich.nodes.find((n) => n.type === 'vendor')!.id;
    const near = neighbourIds(rich, selected);
    const far = rich.nodes.find((n) => !near.has(n.id))!;
    render(<GraphFlat {...props} model={rich} selected={selected} />);
    act(() => watchers.report?.(300, 400));
    const reducer = made.opts[0].nodeReducer as Reducer;
    const data = { color: 'sector colour', label: 'L' };
    expect(reducer(far.id, data).color).toBe(made.dim);
    expect(reducer(far.id, data).label).toBeNull();
    const neighbour = [...near].find((id) => id !== selected)!;
    expect(reducer(neighbour, data).color).toBe('sector colour');

    act(() => made.handlers.get('enterNode')?.({ node: far.id }));
    expect(reducer(far.id, data).color).toBe('sector colour');
    expect(reducer(neighbour, data).color).toBe(neighbourIds(rich, far.id).has(neighbour) ? 'sector colour' : made.dim);
    act(() => made.handlers.get('leaveNode')?.({ node: far.id }));
    expect(reducer(far.id, data).color).toBe(made.dim);
  });

  it('names a hovered node that is not in the label set, and drops the name once the pointer leaves', () => {
    const leaf = rich.nodes.find((n) => !n.labelOn)!;
    render(<GraphFlat {...props} model={rich} selected={null} />);
    act(() => watchers.report?.(300, 400));
    const reducer = made.opts[0].nodeReducer as Reducer;
    const data = { label: leaf.label };
    expect(reducer(leaf.id, data).label).toBeNull();
    act(() => made.handlers.get('enterNode')?.({ node: leaf.id }));
    expect(reducer(leaf.id, data).label).toBe(leaf.label);
    act(() => made.handlers.get('leaveNode')?.({ node: leaf.id }));
    expect(reducer(leaf.id, data).label).toBeNull();
  });

  it('dims nothing when no node is selected or hovered', () => {
    render(<GraphFlat {...props} model={rich} selected={null} />);
    act(() => watchers.report?.(300, 400));
    const reducer = made.opts[0].nodeReducer as Reducer;
    for (const n of rich.nodes.slice(0, 20)) expect(reducer(n.id, { color: 'c' }).color).toBe('c');
  });

  it('dims the facts that do not touch the lit node', () => {
    const selected = rich.nodes.find((n) => n.type === 'vendor')!.id;
    render(<GraphFlat {...props} model={rich} selected={selected} />);
    act(() => watchers.report?.(300, 400));
    const reducer = made.opts[0].edgeReducer as (edge: string, data: Record<string, unknown>) => Record<string, unknown>;
    const g = made.graphs[0] as unknown as { edges: () => string[]; extremities: (e: string) => [string, string] };
    expect(g.edges().length).toBeGreaterThan(0);
    for (const e of g.edges().slice(0, 50)) {
      const touches = g.extremities(e).includes(selected);
      expect(reducer(e, { color: 'c' }).color).toBe(touches ? 'c' : made.dim);
    }
  });
});

describe('GraphFlat seeded from the 3D layout', () => {
  type G = { nodes: () => string[]; getNodeAttribute: (n: string, a: string) => number };
  const coords = (): { xs: number[]; ys: number[] } => {
    const g = made.graphs[0] as unknown as G;
    return { xs: g.nodes().map((n) => g.getNodeAttribute(n, 'x')), ys: g.nodes().map((n) => g.getNodeAttribute(n, 'y')) };
  };

  it('keeps the 3D x/y shape', () => {
    expect(rich.nodes.length).toBeGreaterThan(2);
    const positions = new Map(rich.nodes.map((n, i) => [n.id, { x: i * 0.01, y: -i * 0.02, z: 5 }]));
    render(<GraphFlat {...props} model={rich} positions={{ current: positions }} />);
    act(() => watchers.report?.(300, 400));
    const g = made.graphs[0] as unknown as G;
    for (const n of rich.nodes) {
      expect(g.getNodeAttribute(n.id, 'x')).toBe(positions.get(n.id)!.x);
      expect(g.getNodeAttribute(n.id, 'y')).toBe(positions.get(n.id)!.y);
    }
  });

  it('starts the camera on the selected node, at its 3D x/y', () => {
    const positions = new Map(rich.nodes.map((n, i) => [n.id, { x: i * 0.01, y: -i * 0.02 }]));
    const picked = rich.nodes[1].id;
    render(<GraphFlat {...props} model={rich} selected={picked} positions={{ current: positions }} />);
    act(() => watchers.report?.(300, 400));
    expect(made.cameraStates).toEqual([{ x: positions.get(picked)!.x, y: positions.get(picked)!.y }]);
  });

  it('runs no ForceAtlas2 settle on the 3D positions, and one when it lays the graph out itself', () => {
    const positions = new Map(rich.nodes.map((n, i) => [n.id, { x: i * 0.01, y: -i * 0.02 }]));
    const seeded = render(<GraphFlat {...props} model={rich} positions={{ current: positions }} />);
    act(() => watchers.report?.(300, 400));
    expect(made.graphs).toHaveLength(1);
    expect(made.settles).toBe(0);
    seeded.unmount();
    render(<GraphFlat {...props} model={rich} />);
    act(() => watchers.report?.(300, 400));
    expect(made.graphs).toHaveLength(2);
    expect(made.settles).toBe(1);
  });

  it('uses its own layout when the 3D layout lacks a node', () => {
    const positions = new Map(rich.nodes.slice(1).map((n) => [n.id, { x: 0, y: 0 }]));
    render(<GraphFlat {...props} model={rich} positions={{ current: positions }} />);
    act(() => watchers.report?.(300, 400));
    const { xs } = coords();
    expect(new Set(xs).size).toBeGreaterThan(1);
  });
});

describe('GraphFlat seeding limits', () => {
  type G = { nodes: () => string[]; getNodeAttribute: (n: string, a: string) => number };
  const ratio = (g: G): number => {
    const xs = g.nodes().map((n) => g.getNodeAttribute(n, 'x'));
    const ys = g.nodes().map((n) => g.getNodeAttribute(n, 'y'));
    return (Math.max(...ys) - Math.min(...ys)) / (Math.max(...xs) - Math.min(...xs));
  };

  it('lays the graph out itself when every 3D position is the same point', () => {
    const positions = new Map(rich.nodes.map((n) => [n.id, { x: 3, y: 3 }]));
    render(<GraphFlat {...props} model={rich} positions={{ current: positions }} />);
    act(() => watchers.report?.(300, 400));
    const g = made.graphs[0] as unknown as G;
    expect(new Set(g.nodes().map((n) => g.getNodeAttribute(n, 'x'))).size).toBeGreaterThan(1);
  });

  it('takes the 3D layout on its first build only, not when a later graph replaces it', () => {
    const other = buildGraph(kg, { focus: rich.nodes.find((n) => n.type === 'vendor')!.id, sector: null, relations: RELATIONS, showAll: false }, null);
    const all = [...rich.nodes, ...other.nodes];
    const positions = new Map(all.map((n, i) => [n.id, { x: i * 0.01, y: -i * 0.02 }]));
    const view = render(<GraphFlat {...props} model={rich} positions={{ current: positions }} />);
    act(() => watchers.report?.(300, 400));
    expect(ratio(made.graphs[0] as unknown as G)).toBeCloseTo(2, 5);
    view.rerender(<GraphFlat {...props} model={other} positions={{ current: positions }} />);
    act(() => watchers.report?.(300, 400));
    expect(made.graphs).toHaveLength(2);
    expect(ratio(made.graphs[1] as unknown as G)).not.toBeCloseTo(2, 5);
  });
});

describe('GraphFlat label colours', () => {
  // Vitest hands CSS imports over empty, so tokens.css is read from disk (the runner starts in frontend/web); the
  // page's types have no Node, so fs is typed here.
  type Fs = { readFileSync: (path: string, encoding: 'utf8') => string };
  const tokensCss = (FS as Fs).readFileSync('src/styles/tokens.css', 'utf8');
  type Reducer = (id: string, data: Record<string, unknown>) => Record<string, unknown>;
  const AA = 4.5;
  /** The token blocks of tokens.css: light, the system-dark one and the forced-dark one. */
  const blocks = (): Record<string, string>[] => {
    const found = [...tokensCss.matchAll(/\{([^{}]*--bg:[^{}]*)\}/g)].map((m) => m[1]);
    return found.map((b) => Object.fromEntries([...b.matchAll(/--([\w-]+):(#[0-9A-Fa-f]{6})/g)].map((m) => [m[1], m[2]])));
  };
  const luminance = (hex: string): number => {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
      .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const contrast = (a: string, b: string): number => {
    const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x);
    return (hi + 0.05) / (lo + 0.05);
  };
  const setTokens = (tokens: Record<string, string>): void => {
    for (const [name, value] of Object.entries(tokens)) document.documentElement.style.setProperty(`--${name}`, value);
  };
  afterEach(() => {
    document.documentElement.removeAttribute('style');
    document.documentElement.removeAttribute('data-theme');
  });

  it('reads labels, fact labels and the hover backdrop from tokens at AA contrast on the surface, in light and both dark sets', () => {
    const sets = blocks();
    expect(sets).toHaveLength(3);
    expect(sets[0].surface).not.toBe(sets[2].surface);
    for (const tokens of sets) {
      const colors = flatColors((name) => tokens[name] ?? '');
      expect(colors.label).toBe(tokens.ink);
      expect(colors.backdrop).toBe(tokens.surface);
      expect(contrast(colors.label, tokens.surface)).toBeGreaterThanOrEqual(AA);
      expect(contrast(colors.edgeLabel, tokens.surface)).toBeGreaterThanOrEqual(AA);
      expect(contrast(colors.label, colors.backdrop)).toBeGreaterThanOrEqual(AA);
    }
  });

  // A label at rest sits on a plate of the stage colour, so the facts that cross behind it do not cut its glyphs.
  it('hands Sigma the label colours and the resting label plate of the theme shown, and the new ones once the theme toggles', async () => {
    const [light, , dark] = blocks();
    setTokens(light);
    render(<GraphFlat {...props} model={rich} />);
    act(() => watchers.report?.(300, 400));
    const node = rich.nodes[0].id;
    const nodeReducer = () => made.opts.at(-1)!.nodeReducer as Reducer;
    const edgeReducer = () => made.opts.at(-1)!.edgeReducer as Reducer;
    const edge = () => (made.graphs.at(-1) as unknown as { edges: () => string[] }).edges()[0];
    expect(nodeReducer()(node, {})).toMatchObject({ labelColor: light.ink, backdropColor: light.surface, labelBackgroundColor: light.surface });
    expect(edgeReducer()(edge(), {}).labelColor).toBe(light['ink-2']);

    setTokens(dark);
    await act(async () => { document.documentElement.dataset.theme = 'dark'; });
    act(() => watchers.report?.(300, 400));
    expect(made.opts.length).toBeGreaterThan(1);
    expect(nodeReducer()(node, {})).toMatchObject({ labelColor: dark.ink, backdropColor: dark.surface, labelBackgroundColor: dark.surface });
    expect(edgeReducer()(edge(), {}).labelColor).toBe(dark['ink-2']);
  });
});
