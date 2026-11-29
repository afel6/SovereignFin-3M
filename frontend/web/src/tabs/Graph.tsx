// The knowledge-graph tab: one company's neighbourhood (or every fact), with the facts of the selected node beside it.
import { lazy, Suspense, useEffect, useMemo, useState } from 'react';
import { useShape } from '@/app/useShape';
import { Panel } from '@/components/Panel';
import { SourceNote } from '@/components/SourceNote';
import { buildGraph, defaultFocus, NARROW_PX, pickView, RELATIONS, type GraphFilter, type GraphModel, type GraphView } from '@/lib/graph';
import { useReducedMotion } from '@/lib/motion';
import { hasWebGL } from '@/lib/webgl';
import type { KgNode, KgShape, Relation } from '@/lib/types';
import FactsPanel from './graph/FactsPanel';
import GraphCanvas from './graph/GraphCanvas';
import GraphToolbar from './graph/GraphToolbar';
import type { ViewProps } from './graph/shared';

// Both heavy views load on demand: three.js only for 3D, sigma only for the flat view.
const Graph3D = lazy(() => import('./graph/Graph3D'));
const GraphFlat = lazy(() => import('./graph/GraphFlat').then((m) => ({ default: m.GraphFlat })));

const FULL_HEIGHT = 560;
const MINI_HEIGHT = 300;
const SOURCE = 'data/kg/kg_triples.parquet';

function useWidth(): number {
  const [width, setWidth] = useState(() => window.innerWidth);
  useEffect(() => {
    const on = (): void => setWidth(window.innerWidth);
    window.addEventListener('resize', on);
    return () => window.removeEventListener('resize', on);
  }, []);
  return width;
}

function Drawing({ view, props }: { view: GraphView; props: ViewProps }) {
  if (view === 'canvas') return <GraphCanvas {...props} />;
  return (
    <Suspense fallback={<p className="note">Loading the graph.</p>}>
      {view === 'flat' ? <GraphFlat {...props} /> : <Graph3D {...props} />}
    </Suspense>
  );
}

function toggled(list: readonly Relation[], r: Relation): Relation[] {
  return RELATIONS.filter((x) => (x === r ? !list.includes(x) : list.includes(x)));
}

// A company's neighbourhood opens without shares_vendor_with: those company-to-company facts would join every
// neighbour to every other and hide the company's own vendors. Its legend chip turns them on.
const DEFAULT_RELATIONS: readonly Relation[] = RELATIONS.filter((r) => r !== 'shares_vendor_with');

function sectorsOf(kg: KgShape | null): string[] {
  const set = new Set<string>();
  for (const n of kg?.nodes ?? []) if (n.type === 'company' && n.sector) set.add(n.sector);
  return [...set].sort();
}

type HandlerArgs = {
  filter: GraphFilter; model: GraphModel; view: GraphView;
  patch: (next: Partial<GraphFilter>) => void;
  setSelected: (id: string) => void;
  setChoice: (c: '3d' | 'flat') => void;
};

function toolbarHandlers({ filter, model, view, patch, setSelected, setChoice }: HandlerArgs) {
  return {
    onFocus: (id: string): void => { patch({ focus: id }); setSelected(id); },
    onSector: (sector: string | null): void => patch({ sector }),
    onToggleRelation: (r: Relation): void => patch({ relations: toggled(filter.relations, r) }),
    onShowAll: (): void => patch({ showAll: !filter.showAll }),
    onToggleView: (): void => setChoice(view === '3d' ? 'flat' : '3d'),
    onFind: (n: KgNode): void => {
      if (!model.nodes.some((m) => m.id === n.id)) patch({ focus: n.id });
      setSelected(n.id);
    },
  };
}

export default function Graph({ active }: { active: boolean }) {
  const shape = useShape('kg');
  const reduced = useReducedMotion();
  const width = useWidth();
  const [choice, setChoice] = useState<'3d' | 'flat' | null>(null);
  const [filter, setFilter] = useState<GraphFilter>({ focus: null, sector: null, relations: DEFAULT_RELATIONS, showAll: false });
  const [selected, setSelected] = useState<string | null>(null);
  const kg = shape?.data ?? null;
  const focusId = useMemo(() => (kg === null ? '' : filter.focus ?? defaultFocus(kg)), [kg, filter.focus]);
  const model = useMemo(() => (kg === null ? null : buildGraph(kg, filter, selected)), [kg, filter, selected]);
  const sectors = useMemo(() => sectorsOf(kg), [kg]);
  if (shape === null || kg === null || model === null) return <p className="note" role="status">Loading the knowledge graph.</p>;

  const webgl = hasWebGL();
  const { view, note } = pickView({ webgl, width, reducedMotion: reduced, choice });
  const shownNode: KgNode | null = kg.nodes.find((n) => n.id === (selected ?? focusId)) ?? null;
  const patch = (next: Partial<GraphFilter>): void => setFilter((f) => ({ ...f, ...next }));
  const props: ViewProps = {
    model, selected, showAll: filter.showAll, sectors, onSelect: setSelected, active,
    height: width < NARROW_PX ? MINI_HEIGHT : FULL_HEIGHT,
  };

  return (
    <div>
      <SourceNote sourced={shape} />
      <GraphToolbar
        kg={kg} filter={filter} focusId={focusId} model={model} sectors={sectors} webgl={webgl} viewIsFlat={view === 'flat'} note={note}
        {...toolbarHandlers({ filter, model, view, patch, setSelected, setChoice })}
      />
      <div className="grid-12">
        <Panel title={`Facts around ${shownNode?.label ?? 'the graph'}`} source={SOURCE} kind="f" className="span-8">
          <Drawing view={view} props={props} />
        </Panel>
        <Panel title="Selected node" source={SOURCE} kind="f" className="span-4">
          <FactsPanel kg={kg} node={shownNode} />
        </Panel>
      </div>
    </div>
  );
}
