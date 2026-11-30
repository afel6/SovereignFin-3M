import { motion } from 'motion/react';
import { NotRecorded } from '@/components/Tags';
import { durS, staggerMs, useReducedMotion } from '@/lib/motion';
import type { Citation } from '@/lib/types';

const MS_PER_S = 1000;

export interface CitationsProps {
  citations: Citation[];
  /** The cited ids, shown alone when the source file holds no citation texts (a runs.csv row without its reply line). */
  citedIds: string[];
  /** The source file holds no citations at all. */
  missing: boolean;
  /** Fade in after the answer (a reply that just arrived). */
  fade: boolean;
}

/** The evidence of an answer: each citation folds open to its text. */
export function Citations({ citations, citedIds, missing, fade }: CitationsProps) {
  const reduced = useReducedMotion();
  if (citations.length === 0 && citedIds.length > 0) {
    return (
      <ul className="note">
        {citedIds.map((id, i) => <li key={i}>{id} (citation text not recorded)</li>)}
      </ul>
    );
  }
  if (citations.length === 0) return missing ? <p className="note">Citations: <NotRecorded /></p> : null;
  return (
    <div>
      {citations.map((c, i) => (
        <motion.div
          key={i}
          initial={fade && !reduced ? { opacity: 0 } : false}
          animate={{ opacity: 1 }}
          transition={{ duration: durS('base', reduced), delay: durS('base', reduced) + staggerMs(i, 'items', reduced) / MS_PER_S }}
        >
          <details className="ag-cite">
            <summary>{`[${i + 1}] ${c.source} ${c.ticker ?? ''} ${c.id}`}</summary>
            <p>{c.text}</p>
          </details>
        </motion.div>
      ))}
    </div>
  );
}
