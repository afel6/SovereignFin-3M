import { afterEach, describe, expect, it, vi } from 'vitest';

type GetContext = (this: HTMLCanvasElement, kind: string) => unknown;

/** A fresh copy of the module (it remembers its answer) with getContext answering as `answer` does. */
async function hasWebGLWith(answer: GetContext): Promise<{ hasWebGL: () => boolean; calls: () => number }> {
  vi.resetModules();
  const spy = vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(answer as HTMLCanvasElement['getContext']);
  const { hasWebGL } = await import('./webgl');
  return { hasWebGL, calls: () => spy.mock.calls.length };
}

afterEach(() => { vi.restoreAllMocks(); });

describe('hasWebGL', () => {
  it('is false when the browser gives no WebGL context', async () => {
    const { hasWebGL } = await hasWebGLWith(() => null);
    expect(hasWebGL()).toBe(false);
  });

  it('is true with a WebGL 2 context', async () => {
    const { hasWebGL } = await hasWebGLWith((kind) => (kind === 'webgl2' ? {} : null));
    expect(hasWebGL()).toBe(true);
  });

  it('is true with only a WebGL 1 context', async () => {
    const { hasWebGL } = await hasWebGLWith((kind) => (kind === 'webgl' ? {} : null));
    expect(hasWebGL()).toBe(true);
  });

  it('is false when asking for a context throws', async () => {
    const { hasWebGL } = await hasWebGLWith(() => { throw new Error('GPU process gone'); });
    expect(hasWebGL()).toBe(false);
  });

  it('asks the browser once and keeps the answer', async () => {
    const { hasWebGL, calls } = await hasWebGLWith((kind) => (kind === 'webgl2' ? {} : null));
    expect(hasWebGL()).toBe(true);
    const asked = calls();
    expect(hasWebGL()).toBe(true);
    expect(calls()).toBe(asked);
  });
});
