// Rolling numbers: the digits roll for sighted readers; screen readers get the final text at once.
import { useEffect, useState, type ReactNode } from 'react';
import NumberFlow from '@number-flow/react';
import { motion } from 'motion/react';
import { DUR_MS, durS, EASE, useEntrance } from '@/lib/motion';

const MS_PER_S = 1000;
/** A mark fades in this long after its number starts to roll, once the roll has settled. */
const SETTLE_MS = DUR_MS.story;

/** The value after `delayMs` (0 until then), so a number rolls up from zero on the tab's first visit; at once on a
 * return to the tab and under reduced motion. */
export function useRollIn(value: number, delayMs: number): number {
  const reduced = !useEntrance();
  const [shown, setShown] = useState(reduced ? value : 0);
  useEffect(() => {
    if (reduced) { setShown(value); return undefined; }
    const id = window.setTimeout(() => setShown(value), delayMs);
    return () => window.clearTimeout(id);
  }, [value, delayMs, reduced]);
  return reduced ? value : shown;
}

export interface RollProps {
  value: number;
  /** The final text a screen reader gets. */
  text: string;
  digits?: number;
  prefix?: string;
  suffix?: string;
  animated?: boolean;
  /** Visible text around the number. */
  before?: string;
  after?: string;
}

/** Visual rolling number (hidden from assistive tech) plus the final text as visually hidden text. */
export function Roll({ value, text, digits = 0, prefix, suffix, animated = true, before, after }: RollProps) {
  return (
    <>
      <span aria-hidden="true">
        {before}
        <NumberFlow
          value={value}
          locales="en-US"
          prefix={prefix}
          suffix={suffix}
          animated={animated}
          format={{ minimumFractionDigits: digits, maximumFractionDigits: digits }}
        />
        {after}
      </span>
      <span className="sr">{text}</span>
    </>
  );
}

/** A provenance mark that fades in after the number it belongs to has settled. */
export function LateMark({ delayMs, children }: { delayMs: number; children: ReactNode }) {
  const reduced = !useEntrance();
  return (
    <motion.span
      style={{ display: 'contents' }}
      initial={reduced ? false : { opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ duration: durS('fast', reduced), delay: (delayMs + SETTLE_MS) / MS_PER_S, ease: EASE.out }}
    >
      {children}
    </motion.span>
  );
}
