// The 3D graph's frame-rate floor: sample the frame rate; while it stays under 30 fps, drop bloom, then the link
// particles, then the high pixel ratio, one step per sample window.

export const FPS_FLOOR = 30;
export const SAMPLE_MS = 2000;
const MS_PER_S = 1000;

export type Drop = 'bloom' | 'particles' | 'pixelRatio';
export const DROP_ORDER: readonly Drop[] = ['bloom', 'particles', 'pixelRatio'];

export interface FrameClock {
  now: () => number;
  frame: (cb: () => void) => number;
  cancel: (id: number) => void;
}

const browserClock: FrameClock = {
  now: () => performance.now(),
  frame: (cb) => requestAnimationFrame(cb),
  cancel: (id) => cancelAnimationFrame(id),
};

export interface FpsWatch {
  /** Samples while `on` (the graph shows and the page is visible); a window cut short by a pause is thrown away. */
  run: (on: boolean) => void;
  /** Ends the sampling for good. */
  stop: () => void;
}

/** Counts frames in windows of SAMPLE_MS; each window under FPS_FLOOR calls `onDrop` with the next step of
 * DROP_ORDER. Sampling ends once a window holds the floor or every step is dropped. */
export function watchFps(onDrop: (d: Drop) => void, clock: FrameClock = browserClock): FpsWatch {
  let next = 0;
  let done = false;
  let id: number | null = null;
  let start = 0;
  let frames = 0;

  const pause = (): void => {
    if (id !== null) clock.cancel(id);
    id = null;
  };
  const tick = (): void => {
    id = null;
    frames += 1;
    const elapsed = clock.now() - start;
    if (elapsed >= SAMPLE_MS) {
      if ((frames * MS_PER_S) / elapsed >= FPS_FLOOR) { done = true; return; }
      onDrop(DROP_ORDER[next]);
      next += 1;
      if (next >= DROP_ORDER.length) { done = true; return; }
      start = clock.now();
      frames = 0;
    }
    id = clock.frame(tick);
  };
  return {
    run: (on) => {
      if (done || on === (id !== null)) return;
      if (!on) { pause(); return; }
      start = clock.now();
      frames = 0;
      id = clock.frame(tick);
    },
    stop: () => { done = true; pause(); },
  };
}
