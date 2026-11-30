// One request to the local server: timer plus monotonic-clock limit, whole body read, friendly one-line errors.
import { fmt } from '@/lib/format';

export const MSG = {
  unreadable: 'The server sent a reply this page cannot read.',
  network: 'The local server did not answer.',
  dropped: 'The connection to the local server closed before the answer arrived.',
  timeout: 'The local server took too long to answer.',
  tooLarge: 'The question is too long for the server.',
  invalid: 'The server could not read the question.',
  internal: 'The server hit an internal error.',
  notRecordedCompany: 'This company is not in the recorded snapshot.',
  empty: 'Type a question first.',
  tooLong: 'Questions can be at most 2,000 characters.',
} as const;

export type FetchResult =
  | { ok: true; status: number; data: unknown; headers: Headers }
  | { ok: false; error: string };

const HTTP_OK = 200;
const HTTP_NOT_FOUND = 404;
const HTTP_TOO_LARGE = 413;
const HTTP_INVALID = 422;
const HTTP_INTERNAL = 500;
const HTTP_UNAVAILABLE = 503;
const DIGITS_ONLY = /^\d+$/;

export function detailOf(body: unknown): string | null {
  if (typeof body !== 'object' || body === null) return null;
  const detail = (body as { detail?: unknown }).detail;
  return typeof detail === 'string' ? detail : null;
}

/** The outcome of a reply by its status: 200 is the data, every other status its one friendly line. */
export function interpret(res: Response, data: unknown): FetchResult {
  const { status, headers } = res;
  if (status === HTTP_OK) return { ok: true, status, data, headers };
  if (status === HTTP_TOO_LARGE) return { ok: false, error: MSG.tooLarge };
  if (status === HTTP_INVALID) return { ok: false, error: MSG.invalid };
  if (status === HTTP_INTERNAL) return { ok: false, error: MSG.internal };
  if (status === HTTP_UNAVAILABLE || status === HTTP_NOT_FOUND) {
    const detail = detailOf(data);
    if (detail === null) return { ok: false, error: MSG.unreadable };
    const retry = headers.get('Retry-After');
    const suffix =
      status === HTTP_UNAVAILABLE && retry !== null && DIGITS_ONLY.test(retry)
        ? ` (try again in ${retry} ${fmt.word(Number(retry), 'second')})`
        : '';
    return { ok: false, error: detail + suffix };
  }
  return { ok: false, error: `The server answered with status ${status}.` };
}

/** The time limit of one request: a timer that aborts it and stays set until the whole reply is read, plus the same
 * limit on the monotonic clock, checked again when the reply completes. A caller's `signal` aborts it too. */
export interface Deadline {
  signal: AbortSignal;
  timedOut: () => boolean;
  /** True once the limit has passed, by the timer or by the clock. */
  late: () => boolean;
  /** The one line for a request that failed before its reply was whole. */
  failed: () => FetchResult & { ok: false };
  /** Clears the timer and lets go of the caller's signal. */
  done: () => void;
}

export function deadline(timeoutMs: number, signal?: AbortSignal): Deadline {
  const controller = new AbortController();
  let timedOut = false;
  const began = performance.now();
  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  const onAbort = (): void => controller.abort();
  if (signal) {
    if (signal.aborted) controller.abort();
    else signal.addEventListener('abort', onAbort, { once: true });
  }
  return {
    signal: controller.signal,
    timedOut: () => timedOut,
    late: () => timedOut || performance.now() - began > timeoutMs,
    failed: () => ({ ok: false, error: timedOut ? MSG.timeout : MSG.network }),
    done: () => {
      clearTimeout(timer);
      signal?.removeEventListener('abort', onAbort);
    },
  };
}

/** Reads a reply whole and words it: a body that did not arrive, came too late or is not JSON has its own line. */
export async function readWhole(res: Response, limit: Deadline): Promise<FetchResult> {
  let text: string;
  try {
    text = await res.text();
  } catch {
    return limit.failed();
  }
  if (limit.late()) return { ok: false, error: MSG.timeout };
  let body: unknown;
  try {
    body = JSON.parse(text);
  } catch {
    return { ok: false, error: MSG.unreadable };
  }
  return interpret(res, body);
}

export async function fetchJson(
  url: string,
  init: RequestInit,
  timeoutMs: number,
  signal?: AbortSignal,
): Promise<FetchResult> {
  const limit = deadline(timeoutMs, signal);
  try {
    let res: Response;
    try {
      res = await fetch(url, { ...init, signal: limit.signal });
    } catch {
      return limit.failed();
    }
    return await readWhole(res, limit);
  } finally {
    limit.done();
  }
}
