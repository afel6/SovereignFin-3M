// Flagged invoices per reason; a bar picks the reason the table below filters to.
import { motion } from 'motion/react';
import { Panel } from '@/components/Panel';
import { fmt } from '@/lib/format';
import { DUR_MS, EASE, staggerMs, useEntrance } from '@/lib/motion';
import { reasonLabel } from '@/lib/reasons';
import type { Panel as PanelData, ReasonRow } from '@/lib/types';

export interface ReasonsProps {
  panel: PanelData<ReasonRow>;
  /** The reason kind the table filters to, or undefined for all. */
  picked: { kind: string | null } | null;
  onPick: (kind: string | null) => void;
}

const MS_PER_S = 1000;
/** The bars grow with the Red flags sequence's later beats, after the headline and the exhibit. */
const GROW_AT_MS = 600;

export function Reasons({ panel, picked, onPick }: ReasonsProps) {
  const enter = useEntrance();
  const max = Math.max(1, ...panel.rows.map((r) => r.invoice_count));
  return (
    <Panel title="Why invoices were flagged" source={`${panel.query}: flagged invoices per reason`} kind="q" className="span-4">
      <div className="bars">
        {panel.rows.map((r, i) => (
          <button
            key={i}
            type="button"
            className={r.reason_kind === null ? 'bar none' : 'bar'}
            aria-pressed={picked !== null && picked.kind === r.reason_kind}
            onClick={() => onPick(r.reason_kind)}
          >
            <b>{reasonLabel(r.reason_kind)}</b>
            <motion.span
              style={{ width: `${(r.invoice_count / max) * 100}%`, transformOrigin: 'left' }}
              initial={enter ? { scaleX: 0 } : false} animate={{ scaleX: 1 }}
              transition={{ duration: DUR_MS.slow / MS_PER_S, delay: (GROW_AT_MS + staggerMs(i, 'items', false)) / MS_PER_S, ease: EASE.out }}
            />
            <em>{fmt.int(r.invoice_count)}</em>
          </button>
        ))}
      </div>
      <p className="note">A flag can carry more than one reason. Pick a reason to filter the table.</p>
    </Panel>
  );
}
