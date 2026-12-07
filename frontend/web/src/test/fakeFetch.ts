// A fake fetch whose replies the test controls step by step: the headers arrive (fetch resolves) when the test
// calls respond(), and the body arrives (json() resolves) only when it calls body() or bodyText(); respondStream()
// gives a body the test writes chunk by chunk, read through body.getReader().
import { vi } from 'vitest';

export interface FakeReply {
  /** Resolves json() with this value and text() with its JSON text. */
  body(value: unknown): void;
  /** Resolves text() with this text; json() rejects with a SyntaxError when it is not JSON. */
  bodyText(text: string): void;
  /** Makes json() and text() reject (the connection dropped while the body was read). */
  bodyError(error: Error): void;
}

/** A response body the test sends chunk by chunk, as a server writes an event stream. */
export interface FakeStream {
  /** Sends this text as one chunk of UTF-8 bytes. */
  send(text: string): void;
  /** Sends these bytes as one chunk (to split a character across chunks). */
  sendBytes(bytes: Uint8Array): void;
  /** Ends the body (the server closed the stream). */
  close(): void;
  /** Makes the next read reject (the connection dropped). */
  drop(error?: Error): void;
  /** True once the reader cancelled the body. */
  readonly cancelled: boolean;
}

export interface FakeCall {
  url: string;
  init: RequestInit | undefined;
  /** Resolves fetch with a Response-like object of this status; returns the body controls. */
  respond(status: number, headers?: Record<string, string>): FakeReply;
  /** Resolves fetch with a Response-like object whose body is a stream the test writes. */
  respondStream(status: number, headers?: Record<string, string>): FakeStream;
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

const abortError = (): DOMException => new DOMException('The operation was aborted.', 'AbortError');
const lowerKeys = (headers: Record<string, string>): Record<string, string> =>
  Object.fromEntries(Object.entries(headers).map(([k, v]) => [k.toLowerCase(), v]));

/** The parts of a Response the page reads: status, headers by any case, and a body read whole as text or JSON. */
function responseLike(status: number, headers: Record<string, string>, text: Promise<string>) {
  const lower = lowerKeys(headers);
  return {
    ok: status >= 200 && status < 300,
    status,
    headers: { get: (name: string) => lower[name.toLowerCase()] ?? null },
    text: () => text,
    json: () => text.then((t) => JSON.parse(t) as unknown),
  };
}

function streamBody(onAbort: (stop: () => void) => void): { body: ReadableStream<Uint8Array>; controls: FakeStream } {
  let ctrl!: ReadableStreamDefaultController<Uint8Array>;
  let cancelled = false;
  const body = new ReadableStream<Uint8Array>({
    start(c) { ctrl = c; },
    cancel() { cancelled = true; },
  });
  // A closed, errored or cancelled stream's controller throws a TypeError: the reader already cancelled or the stream
  // already ended, so the bytes have nowhere to go. Any other error is a misused fake and fails the test.
  const safely = (act: () => void): void => {
    try { act(); } catch (e) { if (!(e instanceof TypeError)) throw e; }
  };
  onAbort(() => safely(() => ctrl.error(abortError())));
  const controls: FakeStream = {
    send: (text) => safely(() => ctrl.enqueue(new TextEncoder().encode(text))),
    sendBytes: (bytes) => safely(() => ctrl.enqueue(bytes)),
    close: () => safely(() => ctrl.close()),
    drop: (error = new TypeError('network error')) => safely(() => ctrl.error(error)),
    get cancelled() { return cancelled; },
  };
  return { body, controls };
}

/** One request whose headers and body the test sends; `promise` is what fetch returns. */
export function makeCall(url: string, init: RequestInit | undefined): { call: FakeCall; promise: Promise<unknown> } {
  const head = deferred<unknown>();
  const text = deferred<string>();
  // A body nobody reads may still be rejected by an abort: mark it handled so the run reports no stray rejection.
  text.promise.catch(() => undefined);
  let aborted = false;
  const onAbort: Array<() => void> = [];
  init?.signal?.addEventListener('abort', () => {
    aborted = true;
    const err = abortError();
    head.reject(err);
    text.reject(err);
    onAbort.forEach((stop) => stop());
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
    respondStream(status, headers = {}) {
      const { body, controls } = streamBody((stop) => onAbort.push(stop));
      head.resolve({ ...responseLike(status, headers, text.promise), body });
      return controls;
    },
    respond(status, headers = {}) {
      head.resolve(responseLike(status, headers, text.promise));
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
