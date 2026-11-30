import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { RICH_MODEL as rich, viewProps } from '@/test/graphFixture';
import GraphCanvas, { nearestNode } from './GraphCanvas';

type Pen = { lineWidth: number; globalAlpha: number };
type Call = { name: string; args: unknown[]; pen: Pen };

/** A 2D context that records every drawing call with the line width and alpha it was made with. */
function recordingContext(): { calls: Call[] } {
  const calls: Call[] = [];
  const state: Record<string, unknown> = { lineWidth: 1, globalAlpha: 1 };
  const ctx = new Proxy(state, {
    get: (t, key: string) => (key in t ? t[key] : (...args: unknown[]) => {
      calls.push({ name: key, args, pen: { lineWidth: t.lineWidth as number, globalAlpha: t.globalAlpha as number } });
    }),
    set: (t, key: string, value) => { t[key] = value; return true; },
  });
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation((() => ctx) as unknown as HTMLCanvasElement['getContext']);
  return { calls };
}

const named = (calls: Call[], name: string): Call[] => calls.filter((c) => c.name === name);

/** Argument `i` of a drawing call, which must be a number (an arc's x, y or radius). */
function num(c: Call, i: number): number {
  const v = c.args[i];
  if (typeof v !== 'number') throw new Error(`${c.name} argument ${i} is not a number`);
  return v;
}

afterEach(() => { vi.restoreAllMocks(); });

describe('GraphCanvas', () => {
  it('draws one disc per node and labels only the nodes whose label is on', () => {
    const { calls } = recordingContext();
    render(<GraphCanvas {...viewProps(rich)} />);
    expect(named(calls, 'arc')).toHaveLength(rich.nodes.length);
    expect(named(calls, 'fillText').map((c) => c.args[0])).toEqual(rich.nodes.filter((n) => n.labelOn).map((n) => n.label));
  });

  it('draws the late-payment links last, wider and opaque, so they stay on top', () => {
    const { calls } = recordingContext();
    render(<GraphCanvas {...viewProps(rich)} />);
    const late = rich.edges.filter((e) => e.relation === 'pays_late_to').length;
    expect(late).toBeGreaterThan(0);
    const firstDisc = calls.findIndex((c) => c.name === 'arc');
    const links = named(calls.slice(0, firstDisc), 'stroke').map((c) => c.pen);
    expect(links).toEqual([
      ...Array.from({ length: rich.edges.length - late }, () => ({ lineWidth: 1, globalAlpha: 0.45 })),
      ...Array.from({ length: late }, () => ({ lineWidth: 2.5, globalAlpha: 1 })),
    ]);
  });

  it('draws the selected node larger than the others of its type', () => {
    const company = rich.nodes.find((n) => n.type === 'company')!;
    const { calls } = recordingContext();
    render(<GraphCanvas {...viewProps(rich)} selected={company.id} />);
    const radii = named(calls, 'arc').map((c) => num(c, 2));
    const i = rich.nodes.indexOf(company);
    expect(radii[i]).toBe(9);
    expect(rich.nodes.filter((n, j) => n.type === 'company' && j !== i).every((n) => radii[rich.nodes.indexOf(n)] === 6)).toBe(true);
  });

  it('selects the node a click lands on, and nothing for a click far from every node', () => {
    const { calls } = recordingContext();
    const props = viewProps(rich);
    render(<GraphCanvas {...props} />);
    const at = named(calls, 'arc').map((c, i) => ({ id: rich.nodes[i]!.id, x: num(c, 0), y: num(c, 1) }));
    const alone = at.find((p) => at.every((q) => q === p || Math.hypot(q.x - p.x, q.y - p.y) > 30))!;
    const canvas = screen.getByRole('img', { name: 'Knowledge graph, drawn in 2D' });
    fireEvent.click(canvas, { clientX: alone.x + 3, clientY: alone.y });
    expect(props.onSelect).toHaveBeenCalledWith(alone.id);
    props.onSelect.mockClear();
    fireEvent.click(canvas, { clientX: -100, clientY: -100 });
    expect(props.onSelect).not.toHaveBeenCalled();
  });

  it('draws nothing, and does not fail, when the browser gives no 2D context', () => {
    render(<GraphCanvas {...viewProps(rich)} />);
    expect(screen.getByRole('img', { name: 'Knowledge graph, drawn in 2D' }).tagName).toBe('CANVAS');
  });
});

describe('nearestNode', () => {
  const pos = new Map([['a', { x: 0, y: 0 }], ['b', { x: 10, y: 0 }]]);

  it('picks the closest node within 14 px of the point, the edge included', () => {
    expect(nearestNode(pos, 2, 0)).toBe('a');
    expect(nearestNode(pos, 7, 0)).toBe('b');
    expect(nearestNode(pos, 0, 14)).toBe('a');
  });

  it('picks nothing farther than 14 px from every node', () => {
    expect(nearestNode(pos, 0, 15)).toBeNull();
    expect(nearestNode(new Map(), 0, 0)).toBeNull();
  });
});
