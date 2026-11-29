import { act, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const made = vi.hoisted(() => ({ graphs: [] as { getEdgeAttributes: (a: string, b: string) => Record<string, unknown> }[], opts: [] as Record<string, unknown>[], resize: 0, kill: 0, throwOnCreate: false }));
vi.mock('sigma', () => ({
  default: class {
    constructor(g: (typeof made.graphs)[number], _el: unknown, opts: Record<string, unknown>) {
      if (made.throwOnCreate) throw new Error('Sigma: Container has no width.');
      made.opts.push(opts);
      made.graphs.push(g);
    }
    on() { return this; }
    resize() { made.resize++; }
    refresh() { return undefined; }
    kill() { made.kill++; }
  },
}));
vi.mock('graphology-layout-forceatlas2/worker', () => ({
  default: class { start() { return undefined; } stop() { return undefined; } kill() { return undefined; } },
}));

import { buildGraph, defaultFocus } from '@/lib/graph';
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
  made.opts = []; made.graphs = []; made.resize = 0; made.kill = 0; made.throwOnCreate = false;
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
