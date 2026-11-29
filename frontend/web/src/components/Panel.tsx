import type { ReactNode } from 'react';
import { Mark, type MarkKind } from '@/components/Mark';

export interface PanelProps {
  title: string;
  source: string;
  kind: MarkKind;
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
      <p className="src">Source: {source}<Mark kind={kind} source={source} /></p>
    </section>
  );
}
