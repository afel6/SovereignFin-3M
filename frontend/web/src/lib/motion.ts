// Motion tokens (durations, easings, staggers) and the page's one prefers-reduced-motion check.
// Every animation reads durations through `dur()` or `useReducedMotion()`, so reduced motion means none at all.
import { createContext, createElement, useContext, useEffect, useState, useSyncExternalStore, type ReactNode } from 'react';
import { MotionConfig } from 'motion/react';

const QUERY = '(prefers-reduced-motion: reduce)';

export const DUR_MS = { instant: 80, fast: 160, base: 240, slow: 400, story: 800, camera: 1000 } as const;
export const STAGGER_MS = { tight: 16, items: 40, cap: 320 } as const;
export const EASE = {
  out: [0.22, 1, 0.36, 1],
  in: [0.4, 0, 1, 1],
  move: [0.65, 0, 0.35, 1],
} as const;
/** The Red flags first-load sequence's later beat (t600): the heatmap columns and the reason bars come in together,
 * after the headline and Exhibit A have begun. */
export const PANELS_AT_MS = 600;
export const RISE_PX = 8;
export const SHIFT_PX = 12;

function query(): MediaQueryList | null {
  return typeof window !== 'undefined' && typeof window.matchMedia === 'function' ? window.matchMedia(QUERY) : null;
}

function subscribe(onChange: () => void): () => void {
  const mq = query();
  mq?.addEventListener('change', onChange);
  return () => mq?.removeEventListener('change', onChange);
}

export function prefersReducedMotion(): boolean {
  return query()?.matches ?? false;
}

/** True when the person asked for reduced motion; re-renders when the setting changes. */
export function useReducedMotion(): boolean {
  return useSyncExternalStore(subscribe, prefersReducedMotion, () => false);
}

/** A duration token in milliseconds, 0 under reduced motion. */
export function dur(name: keyof typeof DUR_MS, reduced: boolean): number {
  return reduced ? 0 : DUR_MS[name];
}

/** The same token in seconds, for motion's `transition.duration`. */
export function durS(name: keyof typeof DUR_MS, reduced: boolean): number {
  return dur(name, reduced) / 1000;
}

/** Delay of the i-th item of a staggered list, capped so later items arrive with the last. */
export function staggerMs(i: number, step: keyof typeof STAGGER_MS, reduced: boolean): number {
  return reduced ? 0 : Math.min(i * STAGGER_MS[step], STAGGER_MS.cap);
}

/** Wraps the app so every motion component follows the one reduced-motion check. */
export function MotionRoot({ children }: { children: ReactNode }) {
  const reduced = useReducedMotion();
  return createElement(MotionConfig, { reducedMotion: reduced ? 'always' : 'never' }, children);
}

// Entrances play once per tab per page session: a tab the person comes back to shows its final state at once.
const played = new Set<string>();
const EntranceContext = createContext(true);

/** Lets the entrances inside play only on the first mount of the tab `name` in this page session. */
export function EntranceScope({ name, children }: { name: string; children: ReactNode }) {
  const [first] = useState(() => !played.has(name));
  useEffect(() => { played.add(name); }, [name]);
  return createElement(EntranceContext.Provider, { value: first }, children);
}

/** True when an entrance plays: motion is allowed and this is the first visit of its tab in the session. */
export function useEntrance(): boolean {
  const first = useContext(EntranceContext);
  const reduced = useReducedMotion();
  return first && !reduced;
}
