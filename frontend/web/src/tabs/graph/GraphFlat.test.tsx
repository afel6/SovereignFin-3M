import { act, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const made = vi.hoisted(() => ({ graphs: [] as { getEdgeAttributes: (a: string, b: string) => Record<string, unknown> }[], opts: [] as Record<string, unknown>[], resize: 0, kill: 0, throwOnCreate: false,
  handlers: new Map<string, (e: { node: string }) => void>(),
  // The dim colour is the --rule token read from the page; jsdom has no stylesheet, so it reads as empty.
  dim: '' }));
vi.mock('sigma', () => ({
  default: class {
    constructor(g: (typeof made.graphs)[number], _el: unknown, opts: Record<string, unknown>) {
      if (made.throwOnCreate) throw new Error('Sigma: Container has no width.');
      made.opts.push(opts);
      made.graphs.push(g);
    }
    on(name: string, fn: (e: { node: string }) => void) { made.handlers.set(name, fn); return this; }
    getNodeDisplayData() { return undefined; }
    getCamera() { return { animate: () => Promise.resolve(), setState: () => undefined }; }
    resize() { made.resize++; }
    refresh() { return undefined; }
    kill() { made.kill++; }
  },
}));
vi.mock('graphology-layout-forceatlas2/worker', () => ({
  default: class { start() { return undefined; } stop() { return undefined; } kill() { return undefined; } },
}));

import { buildGraph, defaultFocus, neighbourIds, RELATIONS } from '@/lib/graph';
import { SNAPSHOT } from '@/lib/source';
import { GraphFlat } from './GraphFlat';

type Report = (w: number, h: number) => void;
const watchers = { report: null as Report | null, disconnects: 0 };

class FakeObserver {
  constructor(cb: (entries: { contentRect: { width: number; height: number } }[]) => void) {
    watchers.report = (width, height) => cb([{ contentRect: { width, height } }]);
  }
  observe() { return undefined; }
  disconnect() { watchers.disconnects++; }
}

const kg = SNAPSHOT.kg;
const model = buildGraph(kg, { focus: defaultFocus(kg), sector: null, relations: [], showAll: false }, null);
const props = { model, selected: null, showAll: false, sectors: [], height: 400, onSelect: vi.fn(), active: true };

beforeEach(() => {
  made.opts = []; made.graphs = []; made.resize = 0; made.kill = 0; made.throwOnCreate = false; made.handlers.clear();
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
    expect(made.opts[0]?.settings).toEqual({ allowInvalidContainer: true });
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
  const rich = buildGraph(kg, { focus: defaultFocus(kg), sector: null, relations: RELATIONS, showAll: false }, null);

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
