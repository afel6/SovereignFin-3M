import type { ReactNode } from 'react';
import { Mark, type MarkKind } from '@/components/Mark';

export interface PanelProps {
  title: string;
  source: string;
  /** Provenance mark; none when absent. */
  kind?: MarkKind;
  className?: string;
  id?: string;
  children: ReactNode;
}

/** A titled panel that ends with its source line and provenance mark. */
export function Panel({ title, source, kind, className, id, children }: PanelProps) {
  return (
    <section className={className ? `panel ${className}` : 'panel'} id={id}>
      <h3>{title}</h3>
      {children}
      <p className="src">Source: {source}{kind && <Mark kind={kind} source={source} />}</p>
    </section>
  );
}

const KG_SNAPSHOT_SOURCE = 'frontend/web/src/data/snapshot.json (kg), exported from the knowledge-graph triples';
const KG_LIVE_SOURCE = 'Live route /api/dashboard/kg (knowledge-graph triples on this machine)';

/** Source line and mark for knowledge-graph facts: the committed snapshot is marked, a live reply is not. */
export function kgProvenance(origin: 'live' | 'recorded'): { source: string; kind?: MarkKind } {
  return origin === 'recorded' ? { source: KG_SNAPSHOT_SOURCE, kind: 'f' } : { source: KG_LIVE_SOURCE };
}
