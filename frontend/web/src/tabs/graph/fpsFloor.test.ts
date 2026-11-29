import { describe, expect, it } from 'vitest';
import { DROP_ORDER, FPS_FLOOR, SAMPLE_MS, watchFps, type Drop, type FrameClock } from './fpsFloor';

/** A frame clock the test drives: frames run only when the test plays them. */
function fakeClock() {
  let now = 0;
  let queued: (() => void) | null = null;
  const clock: FrameClock = {
    now: () => now,
    frame: (cb) => { queued = cb; return 1; },
    cancel: () => { queued = null; },
  };
  /** Plays frames at `fps` for `ms`; returns how many frames ran. */
  const play = (fps: number, ms: number): number => {
    let ran = 0;
    for (let t = 0; t < ms && queued; t += 1000 / fps) {
      now += 1000 / fps;
      const cb = queued;
      queued = null;
      cb();
      ran += 1;
    }
    return ran;
  };
  return { clock, play, waiting: () => queued !== null, wait: (ms: number) => { now += ms; } };
}

function watch(c: ReturnType<typeof fakeClock>) {
  const drops: Drop[] = [];
  const w = watchFps((d) => drops.push(d), c.clock);
  w.run(true);
  return { w, drops };
}

describe('watchFps', () => {
  it('drops nothing and stops sampling when the first window holds the floor', () => {
    const c = fakeClock();
    const { drops } = watch(c);
    c.play(60, SAMPLE_MS + 100);
    expect(drops).toEqual([]);
    expect(c.waiting()).toBe(false);
  });

  it('drops nothing for a window at exactly the floor: only a rate under it drops a step', () => {
    const c = fakeClock();
    const { drops } = watch(c);
    // Exactly FPS_FLOOR frames a second over the window, on 25 ms frames so no rounding decides it.
    const frameMs = 25;
    const frames = (FPS_FLOOR * SAMPLE_MS) / 1000;
    c.play(1000 / frameMs, (frames - 1) * frameMs);
    c.wait(SAMPLE_MS - frames * frameMs);
    c.play(1000 / frameMs, frameMs);
    expect(drops).toEqual([]);
    expect(c.waiting()).toBe(false);
  });

  it('drops bloom, then particles, then the pixel ratio while each window stays under the floor, then stops', () => {
    const c = fakeClock();
    const { drops } = watch(c);
    const slow = FPS_FLOOR - 10;
    c.play(slow, SAMPLE_MS + 100);
    expect(drops).toEqual(['bloom']);
    c.play(slow, SAMPLE_MS + 100);
    expect(drops).toEqual(['bloom', 'particles']);
    c.play(slow, SAMPLE_MS + 100);
    expect(drops).toEqual([...DROP_ORDER]);
    expect(c.waiting()).toBe(false);
  });

  it('stops after the first drop that brings the frame rate back over the floor', () => {
    const c = fakeClock();
    const { drops } = watch(c);
    c.play(FPS_FLOOR - 10, SAMPLE_MS + 100);
    c.play(60, SAMPLE_MS + 100);
    expect(drops).toEqual(['bloom']);
    expect(c.waiting()).toBe(false);
  });

  it('throws away a window that a pause cut short: hidden time never counts as slow', () => {
    const c = fakeClock();
    const { w, drops } = watch(c);
    c.play(60, SAMPLE_MS / 2);
    w.run(false);
    expect(c.waiting()).toBe(false);
    c.wait(SAMPLE_MS * 5);
    w.run(true);
    c.play(60, SAMPLE_MS + 100);
    expect(drops).toEqual([]);
  });

  it('drops nothing more once stopped', () => {
    const c = fakeClock();
    const { w, drops } = watch(c);
    w.stop();
    expect(c.waiting()).toBe(false);
    w.run(true);
    c.play(FPS_FLOOR - 10, SAMPLE_MS * 3);
    expect(drops).toEqual([]);
  });
});
