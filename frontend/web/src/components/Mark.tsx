import { useState } from 'react';
import { AnimatePresence, motion } from 'motion/react';
import { Popover, PopoverContent, PopoverPortal, PopoverTrigger } from '@/components/ui/popover';
import { durS, EASE, useReducedMotion } from '@/lib/motion';

export type MarkKind = 'v' | 'q' | 'f';

const GLYPH: Record<MarkKind, string> = { v: '✓', q: 'Σ', f: '§' };
const KIND: Record<MarkKind, string> = {
  v: 'Recomputed by python verify.py',
  q: 'Summed by a read-only database query',
  f: 'Read from a committed results file',
};
const POP_RISE_PX = 4;
const POP_EXIT_S = 0.08;

/** A small provenance mark: opens a popover saying how the number beside it was obtained. */
export function Mark({ kind, source }: { kind: MarkKind; source: string }) {
  const [open, setOpen] = useState(false);
  const reduced = useReducedMotion();
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button type="button" className={`mark mark-${kind}`} aria-label={`${KIND[kind]}: ${source}`}>
          {GLYPH[kind]}
        </button>
      </PopoverTrigger>
      <AnimatePresence>
        {open && (
          <PopoverPortal forceMount>
            <PopoverContent forceMount asChild sideOffset={6} collisionPadding={8}>
              <motion.div
                className="pop"
                initial={{ opacity: 0, y: -POP_RISE_PX }}
                animate={{ opacity: 1, y: 0, transition: { duration: durS('fast', reduced), ease: EASE.out } }}
                exit={{ opacity: 0, transition: { duration: reduced ? 0 : POP_EXIT_S } }}
              >
                <strong>{GLYPH[kind]} {KIND[kind]}</strong>
                <p>{source}</p>
              </motion.div>
            </PopoverContent>
          </PopoverPortal>
        )}
      </AnimatePresence>
    </Popover>
  );
}
