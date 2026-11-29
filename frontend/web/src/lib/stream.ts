// POST /ask/stream: the agent's steps as server-sent events while it works, then its answer (or error) as the
// final event. Read with fetch and a body reader (EventSource cannot POST); falls back to POST /ask when the stream
// route is missing or the connection fails before the first event.
import { detailOf, interpret, MSG } from '@/lib/http';
import { ask, ASK_TIMEOUT_MS, askInit, type AskResult } from '@/lib/source';
import type { AskResponse } from '@/lib/types';

export const STREAM_PATH = '/ask/stream';
const HTTP_OK = 200;
const ROUTE_MISSING = [404, 405];

export interface SseEvent { event: string; data: string }

/** A step event: `running` when a step starts, its status and ms when it ends. Server strings, shown as plain text. */
export interface StreamStep { step: string; status: string; ms?: number }

export interface StreamHooks {
  /** A step event arrived (never called after an abort). */
  onStep: (step: StreamStep) => void;
  /** The stream could not be used; the question now goes to POST /ask, which replies whole. */
  onFallback: () => void;
}

/** Splits a text/event-stream into events as its text arrives, by the event-stream line rules: LF, CRLF or a lone
 * CR ends a line, a blank line ends an event, data lines join with LF, and comments and other fields are ignored. */
export class SseParser {
  private rest = '';
  private name = '';
  private data: string[] = [];

  push(text: string): SseEvent[] {
    this.rest += text;
    const out: SseEvent[] = [];
    for (;;) {
      const at = this.rest.search(/[\r\n]/);
      // A CR at the very end may be the first half of a CRLF: wait for the next chunk.
      if (at < 0 || (this.rest[at] === '\r' && at === this.rest.length - 1)) return out;
      const line = this.rest.slice(0, at);
      this.rest = this.rest.slice(this.rest.startsWith('\r\n', at) ? at + 2 : at + 1);
      const event = this.line(line);
      if (event) out.push(event);
    }
  }

  /** The stream ended: a last line closed by a CR still counts; an unfinished event is dropped. */
  end(text = ''): SseEvent[] {
    const out = this.push(text);
    if (this.rest.endsWith('\r')) {
      const event = this.line(this.rest.slice(0, -1));
      if (event) out.push(event);
    }
    this.rest = '';
    return out;
  }

  private line(line: string): SseEvent | null {
    if (line === '') return this.dispatch();
    if (line.startsWith(':')) return null;
    const colon = line.indexOf(':');
    const field = colon < 0 ? line : line.slice(0, colon);
    const raw = colon < 0 ? '' : line.slice(colon + 1);
    const value = raw.startsWith(' ') ? raw.slice(1) : raw;
    if (field === 'event') this.name = value;
    else if (field === 'data') this.data.push(value);
    return null;
  }

  private dispatch(): SseEvent | null {
    const event = this.data.length === 0 ? null : { event: this.name || 'message', data: this.data.join('\n') };
    this.name = '';
    this.data = [];
    return event;
  }
}

type Final = AskResult | 'fallback';
type Halt = () => AskResult | null;

function parseJson(text: string): { ok: true; value: unknown } | { ok: false } {
  try {
    return { ok: true, value: JSON.parse(text) as unknown };
  } catch {
    return { ok: false };
  }
}

function asStep(value: unknown): StreamStep | null {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return null;
  const v = value as Record<string, unknown>;
  if (typeof v.step !== 'string' || typeof v.status !== 'string') return null;
  return typeof v.ms === 'number' ? { step: v.step, status: v.status, ms: v.ms } : { step: v.step, status: v.status };
}

const UNREADABLE: AskResult = { ok: false, error: MSG.unreadable };

/** What one event means: a step (null: read on), the final answer or error, or an unreadable reply. */
function readEvent(ev: SseEvent, onStep: StreamHooks['onStep']): AskResult | null {
  if (ev.event !== 'step' && ev.event !== 'answer' && ev.event !== 'error') return null;
  const parsed = parseJson(ev.data);
  if (!parsed.ok) return UNREADABLE;
  if (ev.event === 'answer') return { ok: true, reply: parsed.value as AskResponse };
  if (ev.event === 'error') {
    const detail = detailOf(parsed.value);
    return detail === null ? UNREADABLE : { ok: false, error: detail };
  }
  const step = asStep(parsed.value);
  if (step === null) return UNREADABLE;
  onStep(step);
  return null;
}

/** Reads events until the final one; any event seen rules out the fallback (the question already runs). */
async function readStream(body: ReadableStream<Uint8Array>, onStep: StreamHooks['onStep'], halt: Halt, late: () => boolean): Promise<Final> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  const parser = new SseParser();
  let seen = false;
  const finish = (end: AskResult): AskResult => {
    reader.cancel().catch(() => undefined);
    return late() ? { ok: false, error: MSG.timeout } : end;
  };
  for (;;) {
    let chunk: ReadableStreamReadResult<Uint8Array>;
    try {
      chunk = await reader.read();
    } catch {
      return halt() ?? (seen ? { ok: false, error: MSG.dropped } : 'fallback');
    }
    const stopped = halt();
    if (stopped) return finish(stopped);
    const text = chunk.done ? decoder.decode() : decoder.decode(chunk.value, { stream: true });
    for (const ev of chunk.done ? parser.end(text) : parser.push(text)) {
      seen = true;
      const end = readEvent(ev, onStep);
      if (end) return finish(end);
    }
    if (chunk.done) return seen ? { ok: false, error: MSG.dropped } : 'fallback';
  }
}

/** A reply that is not a stream: its body is read whole and worded as for /ask. */
async function statusReply(res: Response, halt: Halt, late: () => boolean): Promise<AskResult> {
  let text: string;
  try {
    text = await res.text();
  } catch {
    return halt() ?? { ok: false, error: MSG.network };
  }
  if (late()) return { ok: false, error: MSG.timeout };
  const parsed = parseJson(text);
  if (!parsed.ok) return UNREADABLE;
  const out = interpret(res, parsed.value);
  return out.ok ? UNREADABLE : out;
}

async function streamOnce(question: string, threadId: string, signal: AbortSignal, onStep: StreamHooks['onStep']): Promise<Final> {
  const controller = new AbortController();
  let timedOut = false;
  const began = performance.now();
  const timer = setTimeout(() => { timedOut = true; controller.abort(); }, ASK_TIMEOUT_MS);
  const onAbort = (): void => controller.abort();
  if (signal.aborted) controller.abort();
  else signal.addEventListener('abort', onAbort, { once: true });
  const halt: Halt = () => (signal.aborted ? { ok: false, error: MSG.network } : timedOut ? { ok: false, error: MSG.timeout } : null);
  const late = (): boolean => timedOut || performance.now() - began > ASK_TIMEOUT_MS;
  const guarded = (step: StreamStep): void => { if (halt() === null) onStep(step); };
  try {
    let res: Response;
    try {
      res = await fetch(STREAM_PATH, { ...askInit(question, threadId), signal: controller.signal });
    } catch {
      return halt() ?? 'fallback';
    }
    if (ROUTE_MISSING.includes(res.status)) {
      res.body?.cancel().catch(() => undefined);
      return halt() ?? 'fallback';
    }
    if (res.status !== HTTP_OK) return await statusReply(res, halt, late);
    if (!res.body) return halt() ?? 'fallback';
    return await readStream(res.body, guarded, halt, late);
  } finally {
    clearTimeout(timer);
    signal.removeEventListener('abort', onAbort);
  }
}

/** Asks through the stream, or through POST /ask when the stream cannot be used. After `signal` aborts, the result
 * is not meant to be shown (no step is handed over and no fallback starts). */
export async function askLive(question: string, threadId: string, signal: AbortSignal, hooks: StreamHooks): Promise<AskResult> {
  const end = await streamOnce(question, threadId, signal, hooks.onStep);
  if (end !== 'fallback') return end;
  if (signal.aborted) return { ok: false, error: MSG.network };
  hooks.onFallback();
  return ask(question, threadId, signal);
}
