// A fake fetch whose replies the test controls step by step: the headers arrive (fetch resolves) when the test
// calls respond(), and the body arrives (json() resolves) only when it calls body() or bodyText().
import { vi } from 'vitest';

export interface FakeReply {
  /** Resolves json() with this value and text() with its JSON text. */
  body(value: unknown): void;
  /** Resolves text() with this text; json() rejects with a SyntaxError when it is not JSON. */
  bodyText(text: string): void;
  /** Makes json() and text() reject (the connection dropped while the body was read). */
  bodyError(error: Error): void;
}

export interface FakeCall {
  url: string;
  init: RequestInit | undefined;
  /** Resolves fetch with a Response-like object of this status; returns the body controls. */
  respond(status: number, headers?: Record<string, string>): FakeReply;
  /** Rejects fetch (a network error). */
  fail(error?: Error): void;
  /** True once the caller aborted this request through init.signal. */
  readonly aborted: boolean;
}

export interface FakeFetch {
  calls: FakeCall[];
  /** Waits until the n-th call (0-based) has been made. */
  call(n: number): Promise<FakeCall>;
}

function deferred<T>() {
  let resolve!: (v: T) => void;
  let reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

function makeCall(url: string, init: RequestInit | undefined) {
  const head = deferred<unknown>();
  const text = deferred<string>();
  // A body nobody reads may still be rejected by an abort: mark it handled so the run reports no stray rejection.
  text.promise.catch(() => undefined);
  let aborted = false;
  init?.signal?.addEventListener('abort', () => {
    aborted = true;
    const err = new DOMException('The operation was aborted.', 'AbortError');
    head.reject(err);
    text.reject(err);
  });
  const reply: FakeReply = {
    body: (value) => text.resolve(JSON.stringify(value)),
    bodyText: (t) => text.resolve(t),
    bodyError: (e) => text.reject(e),
  };
  const call: FakeCall = {
    url,
    init,
    get aborted() { return aborted; },
    respond(status, headers = {}) {
      const lower = Object.fromEntries(Object.entries(headers).map(([k, v]) => [k.toLowerCase(), v]));
      head.resolve({
        ok: status >= 200 && status < 300,
        status,
        headers: { get: (name: string) => lower[name.toLowerCase()] ?? null },
        text: () => text.promise,
        json: () => text.promise.then((t) => JSON.parse(t) as unknown),
      });
      return reply;
    },
    fail(error = new TypeError('Failed to fetch')) { head.reject(error); },
  };
  return { call, promise: head.promise };
}

/** Replaces global fetch for this test (undone by vi.unstubAllGlobals in setup.ts). */
export function installFakeFetch(): FakeFetch {
  const calls: FakeCall[] = [];
  const waiters: Array<() => void> = [];
  const fn = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const { call, promise } = makeCall(String(input), init);
    calls.push(call);
    waiters.splice(0).forEach((w) => w());
    return promise;
  });
  vi.stubGlobal('fetch', fn);
  const call = async (n: number): Promise<FakeCall> => {
    while (calls.length <= n) await new Promise<void>((r) => waiters.push(r));
    return calls[n];
  };
  return { calls, call };
}
