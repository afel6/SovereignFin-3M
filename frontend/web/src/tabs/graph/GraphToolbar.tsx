// Controls above the graph: company, sector, node search, relation toggles, show-all and the view switch.
import { useId, useMemo, useState } from 'react';
import { fmt } from '@/lib/format';
import { NODE_CAP, RELATIONS, searchNodes, type GraphFilter, type GraphModel } from '@/lib/graph';
import type { KgNode, KgShape, Relation } from '@/lib/types';
import { RELATION_LABEL } from './shared';

export interface ToolbarProps {
  kg: KgShape;
  filter: GraphFilter;
  /** The company the view is built around (the filter's focus, or the default one). */
  focusId: string;
  model: GraphModel;
  sectors: readonly string[];
  webgl: boolean;
  viewIsFlat: boolean;
  note: string | null;
  onFocus: (id: string) => void;
  onSector: (sector: string | null) => void;
  onToggleRelation: (relation: Relation) => void;
  onShowAll: () => void;
  onToggleView: () => void;
  onFind: (node: KgNode) => void;
}

function Search({ kg, onFind }: { kg: KgShape; onFind: (node: KgNode) => void }) {
  const id = useId();
  const [text, setText] = useState('');
  const hits = useMemo(() => searchNodes(kg, text), [kg, text]);
  return (
    <>
      <label htmlFor={id}>
        Find a node
        <input id={id} type="text" value={text} onChange={(e) => setText(e.target.value)} />
      </label>
      {hits.length > 0 && (
        <ul className="chips" aria-label="Matching nodes" style={{ listStyle: 'none', padding: 0, margin: 0 }}>
          {hits.map((n) => (
            <li key={n.id}>
              <button type="button" className="chip" title={n.type} onClick={() => { onFind(n); setText(''); }}>{n.label}</button>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

export default function GraphToolbar(p: ToolbarProps) {
  const companies = useMemo(() => p.kg.nodes.filter((n) => n.type === 'company').sort((a, b) => a.label.localeCompare(b.label)), [p.kg]);
  const counts = useMemo(() => {
    const out = new Map<Relation, number>();
    for (const e of p.kg.edges) out.set(e.relation, (out.get(e.relation) ?? 0) + 1);
    return out;
  }, [p.kg]);
  const focusKnown = companies.some((c) => c.id === p.focusId);
  return (
    <div className="kg-bar">
      <div className="kg-row">
        <Search kg={p.kg} onFind={p.onFind} />
        <label>
          Company
          <select name="kg-company" value={p.focusId} onChange={(e) => p.onFocus(e.target.value)}>
            {!focusKnown && <option value={p.focusId}>{p.kg.nodes.find((n) => n.id === p.focusId)?.label ?? p.focusId}</option>}
            {companies.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
          </select>
        </label>
        <label>
          Sector
          <select name="kg-sector" value={p.filter.sector ?? ''} onChange={(e) => p.onSector(e.target.value === '' ? null : e.target.value)}>
            <option value="">All sectors</option>
            {p.sectors.map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </label>
        <button type="button" className="btn" aria-pressed={p.filter.showAll} onClick={p.onShowAll}>
          {`Show all ${fmt.count(p.model.totalEdges, 'fact')}`}
        </button>
        <button type="button" className="btn" disabled={!p.webgl} onClick={p.onToggleView}>{p.viewIsFlat ? '3D view' : 'Flat view'}</button>
      </div>
      {p.note !== null && <p className="note">{p.note}</p>}
      {p.model.capped && (
        <p className="note">{`Showing the ${NODE_CAP} most connected of ${fmt.count(p.model.totalNodes, 'node')} and the ${fmt.count(p.model.edges.length, 'fact')} between them. Search finds any node.`}</p>
      )}
      <div className="chips" role="group" aria-label="Relations">
        {RELATIONS.map((r) => (
          <button key={r} type="button" className="chip" aria-pressed={p.filter.relations.includes(r)} onClick={() => p.onToggleRelation(r)}>
            <i className={`kg-sw kg-${r}`} />
            {`${RELATION_LABEL[r]}: ${fmt.int(counts.get(r) ?? 0)}`}
          </button>
        ))}
      </div>
    </div>
  );
}
