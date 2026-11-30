import type { ReactNode } from 'react';
import * as Dialog from '@radix-ui/react-dialog';
import { AnimatePresence, motion } from 'motion/react';
import { X } from 'lucide-react';
import { durS, EASE, useReducedMotion } from '@/lib/motion';

export interface SheetProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  title: ReactNode;
  children: ReactNode;
  onCloseAutoFocus?: (e: Event) => void;
}

/** How long the sheet takes to slide in. */
export const SHEET_ENTER_MS = 280;
const EXIT_MS = 200;

/** A side panel over a scrim: slides in from the right, closes on Esc, the scrim or the close button. */
export function Sheet({ open, onOpenChange, title, children, onCloseAutoFocus }: SheetProps) {
  const reduced = useReducedMotion();
  const enter = reduced ? 0 : SHEET_ENTER_MS / 1000;
  const exit = reduced ? 0 : EXIT_MS / 1000;
  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <AnimatePresence>
        {open && (
          <Dialog.Portal forceMount>
            <Dialog.Overlay forceMount asChild>
              <motion.div
                className="scrim"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1, transition: { duration: durS('base', reduced) } }}
                exit={{ opacity: 0, transition: { duration: durS('fast', reduced) } }}
              />
            </Dialog.Overlay>
            <Dialog.Content
              forceMount
              asChild
              aria-modal="true"
              aria-describedby={undefined}
              onCloseAutoFocus={onCloseAutoFocus}
            >
              <motion.div
                className="drawer"
                initial={{ x: '100%' }}
                animate={{ x: 0, transition: { duration: enter, ease: EASE.out } }}
                exit={{ x: '100%', transition: { duration: exit, ease: EASE.in } }}
              >
                <div className="dr-top">
                  <Dialog.Title asChild><h2>{title}</h2></Dialog.Title>
                  <Dialog.Close asChild>
                    <button type="button" className="btn" aria-label="Close"><X aria-hidden size={16} /></button>
                  </Dialog.Close>
                </div>
                {children}
              </motion.div>
            </Dialog.Content>
          </Dialog.Portal>
        )}
      </AnimatePresence>
    </Dialog.Root>
  );
}
