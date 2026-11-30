import { describe, expect, it } from 'vitest';
import { SNAPSHOT } from '@/lib/source';
import type { KgEdge, KgNode, Relation } from '@/lib/types';
import {
  LABEL_CAP, NARROW_PX, NODE_CAP, NOTE, PARTICLE_LINK_CAP, RELATIONS,
  buildGraph, defaultFocus, factsOf, layout2d, neighbourIds, particleEdges, pickView, searchNodes,
  type GraphFilter, type GraphModel,
} from '@/lib/graph';

const kg = SNAPSHOT.kg;
const byId = new Map(kg.nodes.map((n) => [n.id, n]));
const touching = (id: string) => kg.edges.filter((e) => e.source === id || e.target === id);
const degreeOf = (id: string) => touching(id).length;
const filter = (over: Partial<GraphFilter> = {}): GraphFilter => ({
  focus: null, sector: null, relations: RELATIONS, showAll: false, ...over,
});
const ids = (nodes: { id: string }[]) => new Set(nodes.map((n) => n.id));
const neighbours = (id: string, rels: readonly Relation[] = RELATIONS) =>
  new Set(touching(id).filter((e) => rels.includes(e.relation)).map((e) => (e.source === id ? e.target : e.source)));
const companies = kg.nodes.filter((n) => n.type === 'company');
const lateTargets = (id: string) =>
  kg.edges.filter((e) => e.relation === 'pays_late_to' && e.source === id).map((e) => e.target);
const heavyLatePayer = [...companies].sort((a, b) => lateTargets(b.id).length - lateTargets(a.id).length)[0]!.id;
const edgeKey = (e: KgEdge) => `${e.source}|${e.target}|${e.relation}|${e.source_ref}`;

describe('pickView', () => {
  const base = { webgl: true, width: 1280, reducedMotion: false, choice: null } as const;
  it('uses the canvas with the WebGL note whatever the choice', () => {
    for (const choice of [null, '3d', 'flat'] as const) {
      expect(pickView({ ...base, webgl: false, choice })).toEqual({ view: 'canvas', note: NOTE.noWebgl });
    }
    expect(NOTE.noWebgl).toBe('3D needs WebGL; showing 2D.');
  });
  it('honours an explicit choice without a note', () => {
    expect(pickView({ ...base, width: 300, reducedMotion: true, choice: '3d' })).toEqual({ view: '3d', note: null });
    expect(pickView({ ...base, choice: 'flat' })).toEqual({ view: 'flat', note: null });
  });
  it('goes flat under the narrow width only', () => {
    expect(pickView({ ...base, width: NARROW_PX - 1 })).toEqual({ view: 'flat', note: NOTE.narrow });
    expect(pickView({ ...base, width: NARROW_PX })).toEqual({ view: '3d', note: null });
  });
  it('goes flat for reduced motion', () => {
    expect(pickView({ ...base, reducedMotion: true })).toEqual({ view: 'flat', note: NOTE.reduced });
  });
  it('defaults to 3d', () => {
    expect(pickView(base)).toEqual({ view: '3d', note: null });
  });
});

describe('defaultFocus', () => {
  it('is the company with the most edges', () => {
    const focus = defaultFocus(kg);
    expect(byId.get(focus)?.type).toBe('company');
    expect(degreeOf(focus)).toBe(Math.max(...companies.map((c) => degreeOf(c.id))));
  });
});

describe('buildGraph default view', () => {
  const focus = defaultFocus(kg);
  const model = buildGraph(kg, filter(), null);
  it('holds the focus and exactly its neighbours', () => {
    expect(ids(model.nodes)).toEqual(new Set([focus, ...neighbours(focus)]));
    expect(model.nodes.length).toBeLessThan(NODE_CAP / 2);
    expect(model.capped).toBe(false);
  });
  it('uses an explicit focus', () => {
    const other = heavyLatePayer;
    expect(ids(buildGraph(kg, filter({ focus: other }), null).nodes)).toEqual(new Set([other, ...neighbours(other)]));
  });
  it('keeps every edge between kept nodes and reports kg totals', () => {
    const kept = ids(model.nodes);
    const expected = kg.edges.filter((e) => kept.has(e.source) && kept.has(e.target));
    expect(new Set(model.edges.map(edgeKey))).toEqual(new Set(expected.map(edgeKey)));
    expect(model.totalNodes).toBe(kg.nodes.length);
    expect(model.totalEdges).toBe(kg.edges.length);
  });
  it('gives each node its degree in the whole kg and labels the focus', () => {
    for (const n of model.nodes) expect(n.degree).toBe(degreeOf(n.id));
    expect(model.nodes.find((n) => n.id === focus)?.labelOn).toBe(true);
  });
  it('marks the ends of pays_late_to edges in the model as late', () => {
    const lateEnds = new Set(model.edges.filter((e) => e.relation === 'pays_late_to').flatMap((e) => [e.source, e.target]));
    for (const n of model.nodes) expect(n.late).toBe(lateEnds.has(n.id));
  });
});

describe('buildGraph relation filter', () => {
  it('drops a disabled relation and nodes reachable only through it', () => {
    const focus = heavyLatePayer;
    const relations = RELATIONS.filter((r) => r !== 'pays_late_to');
    const model = buildGraph(kg, filter({ focus, relations }), null);
    expect(model.edges.every((e) => e.relation !== 'pays_late_to')).toBe(true);
    expect(ids(model.nodes)).toEqual(new Set([focus, ...neighbours(focus, relations)]));
    const onlyLate = lateTargets(focus).filter((t) => !neighbours(focus, relations).has(t));
    for (const t of onlyLate) expect(ids(model.nodes).has(t)).toBe(false);
  });
  it('removes a vendor reached only through the disabled relation', () => {
    const small = {
      nodes: [
        { id: 'c', label: 'C', type: 'company' },
        { id: 'v1', label: 'V1', type: 'vendor' },
        { id: 'v2', label: 'V2', type: 'vendor' },
      ],
      edges: [
        { source: 'c', target: 'v1', relation: 'supplied_by', source_ref: 'r1' },
        { source: 'c', target: 'v2', relation: 'pays_late_to', source_ref: 'r2' },
      ],
    } as unknown as typeof kg;
    const rels = RELATIONS.filter((r) => r !== 'pays_late_to');
    expect(ids(buildGraph(small, filter({ focus: 'c', relations: rels }), null).nodes)).toEqual(new Set(['c', 'v1']));
    expect(ids(buildGraph(small, filter({ focus: 'c' }), null).nodes)).toEqual(new Set(['c', 'v1', 'v2']));
  });
  it('shows only the focus with no relation enabled', () => {
    const model = buildGraph(kg, filter({ relations: [] }), null);
    expect(model.nodes.length).toBe(1);
    expect(model.edges).toEqual([]);
  });
});

describe('buildGraph sector filter', () => {
  const focus = defaultFocus(kg);
  const focusSector = byId.get(focus)?.sector;
  const otherSector = companies.find((c) => c.sector !== focusSector)!.sector!;
  it('drops other-sector companies but keeps the focus', () => {
    const model = buildGraph(kg, filter({ sector: otherSector }), null);
    expect(ids(model.nodes).has(focus)).toBe(true);
    for (const n of model.nodes) if (n.type === 'company' && n.id !== focus) expect(n.sector).toBe(otherSector);
  });
  it('applies to show all too', () => {
    const model = buildGraph(kg, filter({ sector: focusSector!, showAll: true }), null);
    for (const n of model.nodes) if (n.type === 'company') expect(n.sector).toBe(focusSector);
  });
});

describe('buildGraph show all (caps)', () => {
  // Ties keep the smaller id, so the lowest-degree node with the largest id is the first one the cap cuts.
  const lowest: KgNode = [...kg.nodes].sort((a, b) => degreeOf(a.id) - degreeOf(b.id) || (a.id < b.id ? 1 : -1))[0]!;
  const model = buildGraph(kg, filter({ showAll: true }), null);
  it('caps nodes and reports totals', () => {
    expect(model.nodes.length).toBe(NODE_CAP);
    expect(model.capped).toBe(true);
    expect(model.totalNodes).toBe(1866);
    expect(model.totalEdges).toBe(6447);
  });
  it('caps labels', () => {
    expect(model.nodes.filter((n) => n.labelOn).length).toBeLessThanOrEqual(LABEL_CAP);
  });
  it('keeps only edges between kept nodes', () => {
    const kept = ids(model.nodes);
    for (const e of model.edges) expect(kept.has(e.source) && kept.has(e.target)).toBe(true);
  });
  it('drops a disabled relation from the edges', () => {
    const rels = RELATIONS.filter((r) => r !== 'pays_late_to');
    expect(buildGraph(kg, filter({ showAll: true, relations: rels }), null).edges.some((e) => e.relation === 'pays_late_to')).toBe(false);
  });
  it('keeps the most connected nodes', () => {
    const kept = ids(model.nodes);
    const minKept = Math.min(...model.nodes.map((n) => n.degree));
    for (const n of kg.nodes) if (!kept.has(n.id)) expect(degreeOf(n.id)).toBeLessThanOrEqual(minKept);
  });
  it('keeps a selected low-degree node and the focus under the cap', () => {
    expect(ids(model.nodes).has(lowest.id)).toBe(false);
    const focus = defaultFocus(kg);
    const sel = buildGraph(kg, filter({ showAll: true }), lowest.id);
    expect(sel.nodes.length).toBe(NODE_CAP);
    expect(ids(sel.nodes).has(lowest.id)).toBe(true);
    expect(ids(sel.nodes).has(focus)).toBe(true);
  });
});

describe('labels', () => {
  it('labels the selected company and its late-payment targets, within the cap', () => {
    const sel = heavyLatePayer;
    const targets = lateTargets(sel);
    expect(targets.length).toBeGreaterThan(1);
    for (const showAll of [false, true]) {
      const model = buildGraph(kg, filter({ focus: sel, showAll }), sel);
      const on = new Set(model.nodes.filter((n) => n.labelOn).map((n) => n.id));
      expect(on.size).toBeLessThanOrEqual(LABEL_CAP);
      expect(on.has(sel)).toBe(true);
      for (const t of targets) expect(on.has(t)).toBe(true);
    }
  });
});

describe('particleEdges', () => {
  it('is empty when showing all', () => {
    expect(particleEdges(buildGraph(kg, filter({ showAll: true }), null), null, true)).toEqual([]);
  });
  it('holds late edges and edges touching the selection, without duplicates', () => {
    const sel = heavyLatePayer;
    const model = buildGraph(kg, filter({ focus: sel }), sel);
    const out = particleEdges(model, sel, false);
    expect(new Set(out.map(edgeKey)).size).toBe(out.length);
    const want = model.edges.filter((e) => e.relation === 'pays_late_to' || e.source === sel || e.target === sel);
    const wanted = new Set(want.map(edgeKey));
    for (const e of out) expect(wanted.has(edgeKey(e))).toBe(true);
    expect(out.length).toBe(Math.min(wanted.size, PARTICLE_LINK_CAP));
  });
  it('never exceeds the cap on a model with many late edges', () => {
    const lateOnly = buildGraph(kg, filter({ showAll: true }), null);
    expect(lateOnly.edges.filter((e) => e.relation === 'pays_late_to').length).toBeGreaterThan(PARTICLE_LINK_CAP);
    expect(particleEdges(lateOnly, null, false).length).toBeLessThanOrEqual(PARTICLE_LINK_CAP);
  });
});

describe('factsOf', () => {
  const id = heavyLatePayer;
  const facts = factsOf(kg, id);
  it('lists every edge touching the node with the other end and direction', () => {
    expect(facts.length).toBe(degreeOf(id));
    for (const f of facts) {
      const match = touching(id).find(
        (e) => e.relation === f.relation && e.source_ref === f.source_ref
          && (f.direction === 'out' ? e.source === id && e.target === f.other.id : e.target === id && e.source === f.other.id),
      );
      expect(match).toBeDefined();
      expect(f.other).toEqual(byId.get(f.other.id));
    }
  });
  it('orders by relation order then other label', () => {
    for (let i = 1; i < facts.length; i += 1) {
      const a = facts[i - 1]!, b = facts[i]!;
      const ra = RELATIONS.indexOf(a.relation), rb = RELATIONS.indexOf(b.relation);
      expect(ra).toBeLessThanOrEqual(rb);
      if (ra === rb) expect(a.other.label.localeCompare(b.other.label) <= 0 || a.other.label <= b.other.label).toBe(true);
    }
  });
  it('marks pays_late_to out for the payer and in for the vendor', () => {
    const edge = kg.edges.find((e) => e.relation === 'pays_late_to')!;
    expect(factsOf(kg, edge.source).some((f) => f.relation === 'pays_late_to' && f.direction === 'out' && f.other.id === edge.target)).toBe(true);
    expect(factsOf(kg, edge.target).some((f) => f.relation === 'pays_late_to' && f.direction === 'in' && f.other.id === edge.source)).toBe(true);
  });
  it('is empty for an id that is not in the kg', () => {
    expect(factsOf(kg, 'no-such-node')).toEqual([]);
  });
});

describe('searchNodes', () => {
  it('returns nothing for empty text', () => {
    expect(searchNodes(kg, '')).toEqual([]);
  });
  it('matches label substrings case-insensitively', () => {
    const upper = searchNodes(kg, 'APPLE');
    expect(upper.map((n) => n.id)).toEqual(searchNodes(kg, 'apple').map((n) => n.id));
    expect(upper.some((n) => n.label === 'Apple Inc.')).toBe(true);
    for (const n of upper) expect(n.label.toLowerCase()).toContain('apple');
  });
  it('orders by label', () => {
    const labels = searchNodes(kg, 'a').map((n) => n.label);
    for (let i = 1; i < labels.length; i += 1) {
      expect(labels[i - 1]!.localeCompare(labels[i]!) <= 0 || labels[i - 1]! <= labels[i]!).toBe(true);
    }
  });
  it('limits to 20 by default and to the given limit', () => {
    expect(kg.nodes.filter((n) => n.label.toLowerCase().includes('a')).length).toBeGreaterThan(20);
    expect(searchNodes(kg, 'a').length).toBe(20);
    expect(searchNodes(kg, 'a', 3).length).toBe(3);
  });
  it('finds nothing for text no label holds', () => {
    expect(searchNodes(kg, 'zzzz-no-such-label')).toEqual([]);
  });
});

describe('layout2d', () => {
  const model = buildGraph(kg, filter({ showAll: true }), null);
  const W = 900, H = 600;
  const pos = layout2d(model, W, H);
  it('places every node inside the box', () => {
    expect(pos.size).toBe(model.nodes.length);
    for (const n of model.nodes) {
      const p = pos.get(n.id)!;
      expect(p.x).toBeGreaterThanOrEqual(0);
      expect(p.x).toBeLessThanOrEqual(W);
      expect(p.y).toBeGreaterThanOrEqual(0);
      expect(p.y).toBeLessThanOrEqual(H);
    }
  });
  it('is deterministic', () => {
    expect([...layout2d(model, W, H)]).toEqual([...pos]);
  });
});

describe('neighbourIds', () => {
  const tiny: GraphModel = {
    nodes: [], totalNodes: 0, totalEdges: 0, capped: false,
    edges: [
      { source: 'c0', target: 'v1', relation: 'supplied_by', source_ref: 'r' },
      { source: 'c0', target: 's1', relation: 'operates_in_sector', source_ref: 'r' },
      { source: 'c2', target: 'v1', relation: 'pays_late_to', source_ref: 'r' },
    ],
  };

  it('holds the node and every node one shown fact away, in either direction', () => {
    expect([...neighbourIds(tiny, 'v1')].sort()).toEqual(['c0', 'c2', 'v1']);
    expect([...neighbourIds(tiny, 'c0')].sort()).toEqual(['c0', 's1', 'v1']);
  });

  it('holds only the node itself when it has no shown fact', () => {
    expect([...neighbourIds(tiny, 'x9')]).toEqual(['x9']);
  });
});
