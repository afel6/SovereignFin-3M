import { afterEach, describe, expect, it, vi } from 'vitest';
import { READABLE, WRONG_SHAPES } from '@/test/askShapes';
import { installFakeFetch, type FakeCall, type FakeFetch, type FakeStream } from '@/test/fakeFetch';
import { frame } from '@/test/sse';
import { ASK_TIMEOUT_MS, MSG } from '@/lib/source';
import { askLive, SseParser, STREAM_PATH, type StreamStep } from '@/lib/stream';
import type { AskResponse } from '@/lib/types';

const THREAD = 'thread-1';
const QUESTION = 'Which vendors does Apple pay late?';
const REPLY: AskResponse = {
  answer: 'Apple pays two vendors late [1].', outcome: 'answered', citations: [], chart: null, route: ['sql'],
  latency_ms: 1200, mode: 'cloud', warnings: [],
  trace: [{ step: 'plan', ms: 900, status: 'ok' }, { step: 'sql', ms: 40, status: 'ok' }],
};

/** Only catches a hang: the wait ends as soon as the step arrives. */
const WAIT_LIMIT_MS = 30_000;
const running = (step: string): string => frame('step', { step, status: 'running' });
const ended = (step: string, ms: number, status = 'ok'): string => frame('step', { step, status, ms });

afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

interface Started {
  fake: FakeFetch;
  call: FakeCall;
  steps: StreamStep[];
  fallbacks: number;
  result: ReturnType<typeof askLive>;
  controller: AbortController;
}

async function start(): Promise<Started> {
  const fake = installFakeFetch();
  const steps: StreamStep[] = [];
  const state = { fallbacks: 0 };
  const controller = new AbortController();
  const result = askLive(QUESTION, THREAD, controller.signal, {
    onStep: (s) => steps.push(s),
    onFallback: () => { state.fallbacks += 1; },
  });
  const call = await fake.call(0);
  return { fake, call, steps, get fallbacks() { return state.fallbacks; }, result, controller };
}

/** Waits until `n` steps have been handed over (the reader runs on promise ticks). */
async function stepsReach(s: Started, n: number): Promise<void> {
  await vi.waitFor(() => expect(s.steps).toHaveLength(n), { timeout: WAIT_LIMIT_MS });
}

describe('SseParser', () => {
  it('reads an event and its one-line JSON data', () => {
    const p = new SseParser();
    expect(p.push(running('plan'))).toEqual([{ event: 'step', data: '{"step":"plan","status":"running"}' }]);
  });

  it('keeps an event split mid-line across chunks until its blank line arrives', () => {
    const p = new SseParser();
    const text = ended('plan', 912);
    expect(p.push(text.slice(0, 9))).toEqual([]);
    expect(p.push(text.slice(9, 30))).toEqual([]);
    expect(p.push(text.slice(30))).toEqual([{ event: 'step', data: '{"step":"plan","status":"ok","ms":912}' }]);
  });

  it('ends lines on CRLF, LF or a lone CR, and reads a CR at a chunk end followed by LF as one line end', () => {
    const p = new SseParser();
    expect(p.push('event: a\r\ndata: 1\r\n\r\nevent: b\rdata: 2\r\r')).toEqual([{ event: 'a', data: '1' }]);
    expect(p.push('\n')).toEqual([{ event: 'b', data: '2' }]);
    expect(p.push('data: 3\r')).toEqual([]);
    expect(p.push('\n\r\n')).toEqual([{ event: 'message', data: '3' }]);
  });

  it('joins data lines with LF, drops one leading space only, and ignores comments and other fields', () => {
    const p = new SseParser();
    const text = ': keep-alive\nid: 7\nretry: 10\nevent: step\ndata:  two spaces\ndata:x\ndata\n\n';
    expect(p.push(text)).toEqual([{ event: 'step', data: ' two spaces\nx\n' }]);
  });

  it('sends nothing for a blank line without data and resets the event name after each event', () => {
    const p = new SseParser();
    expect(p.push('event: step\n\n')).toEqual([]);
    expect(p.push('data: a\n\n')).toEqual([{ event: 'message', data: 'a' }]);
  });

  it('drops an unfinished event at the end of the stream, and ends a last line closed by a CR', () => {
    expect(new SseParser().end('event: step\ndata: {"step"')).toEqual([]);
    expect(new SseParser().end('data: a\r\r')).toEqual([{ event: 'message', data: 'a' }]);
  });
});

describe('askLive over POST /ask/stream', () => {
  it('posts the /ask body to /ask/stream', async () => {
    const s = await start();
    expect(s.call.url).toBe(STREAM_PATH);
    expect(s.call.init?.method).toBe('POST');
    expect(new Headers(s.call.init?.headers).get('Content-Type')).toBe('application/json');
    expect(JSON.parse(String(s.call.init?.body))).toEqual({ question: QUESTION, mode: 'cloud', thread_id: THREAD });
  });

  it('hands over each step as its event arrives, before the next one is sent', async () => {
    const s = await start();
    const body = s.call.respondStream(200, { 'content-type': 'text/event-stream' });
    body.send(running('plan'));
    await stepsReach(s, 1);
    expect(s.steps).toEqual([{ step: 'plan', status: 'running' }]);
    body.send(ended('plan', 912));
    await stepsReach(s, 2);
    expect(s.steps[1]).toEqual({ step: 'plan', status: 'ok', ms: 912 });
    body.send(frame('answer', REPLY));
    expect(await s.result).toEqual({ ok: true, reply: REPLY });
    expect(s.fake.calls).toHaveLength(1);
  });

  it('reads nothing after the answer event and cancels the body', async () => {
    const s = await start();
    const body = s.call.respondStream(200);
    body.send(frame('answer', REPLY) + ended('kg', 0, 'skipped'));
    expect(await s.result).toEqual({ ok: true, reply: REPLY });
    expect(s.steps).toEqual([]);
    expect(body.cancelled).toBe(true);
  });

  it('reads an event whose character is split across two byte chunks', async () => {
    const s = await start();
    const body = s.call.respondStream(200);
    const bytes = new TextEncoder().encode(frame('error', { detail: 'Café unavailable' }));
    const cut = bytes.indexOf(0xc3) + 1;
    body.sendBytes(bytes.slice(0, cut));
    body.sendBytes(bytes.slice(cut));
    expect(await s.result).toEqual({ ok: false, error: 'Café unavailable' });
  });

  it('shows the error event detail as the error line', async () => {
    const s = await start();
    const body = s.call.respondStream(200);
    body.send(running('plan') + frame('error', { detail: 'LLM unavailable' }));
    expect(await s.result).toEqual({ ok: false, error: 'LLM unavailable' });
    expect(s.fake.calls).toHaveLength(1);
  });

  it('ignores events with names it does not know', async () => {
    const s = await start();
    const body = s.call.respondStream(200);
    body.send(frame('ping', '{}') + 'data: hello\n\n' + frame('answer', REPLY));
    expect(await s.result).toEqual({ ok: true, reply: REPLY });
    expect(s.steps).toEqual([]);
  });

  it.each([
    ['answer', 'not json'],
    ['step', '{"step":"plan"'],
    ['step', '"plan"'],
    ['error', '{"message":"no detail"}'],
  ])('says the reply cannot be read for a malformed %s event, and stops there', async (event, data) => {
    const s = await start();
    const body = s.call.respondStream(200);
    body.send(frame(event, data) + ended('plan', 5));
    expect(await s.result).toEqual({ ok: false, error: MSG.unreadable });
    expect(s.steps).toEqual([]);
    expect(s.fake.calls).toHaveLength(1);
  });

  it.each(WRONG_SHAPES)('says the reply cannot be read for an answer event of the wrong shape: %s', async (_, data) => {
    const s = await start();
    s.call.respondStream(200).send(frame('answer', data));
    expect(await s.result).toEqual({ ok: false, error: MSG.unreadable });
    expect(s.fake.calls).toHaveLength(1);
  });

  it.each(READABLE)('hands over an answer event with %s as it came', async (_, data) => {
    const s = await start();
    s.call.respondStream(200).send(frame('answer', data));
    expect(await s.result).toEqual({ ok: true, reply: data });
  });
});

describe('askLive falling back to POST /ask', () => {
  async function fallsBack(s: Started): Promise<void> {
    const ask = await s.fake.call(1);
    expect(ask.url).toBe('/ask');
    expect(ask.init?.body).toBe(s.call.init?.body);
    ask.respond(200).body(REPLY);
    expect(await s.result).toEqual({ ok: true, reply: REPLY });
    expect(s.fallbacks).toBe(1);
  }

  it.each([404, 405])('falls back when the stream route answers %i', async (status) => {
    const s = await start();
    s.call.respond(status).bodyText('<html>no such route</html>');
    await fallsBack(s);
  });

  it('falls back when the connection fails before the headers', async () => {
    const s = await start();
    s.call.fail();
    await fallsBack(s);
  });

  it('falls back when the body drops before the first event', async () => {
    const s = await start();
    const body = s.call.respondStream(200);
    body.send(': only a comment\nevent: st');
    body.drop();
    await fallsBack(s);
  });

  it('falls back when the stream ends with no event', async () => {
    const s = await start();
    s.call.respondStream(200).close();
    await fallsBack(s);
  });

  it.each([
    ['drops', (b: FakeStream) => b.drop()],
    ['ends', (b: FakeStream) => b.close()],
  ])('never falls back after the first event: a stream that %s before the answer is an error', async (_, end) => {
    const s = await start();
    const body = s.call.respondStream(200);
    body.send(running('plan'));
    await stepsReach(s, 1);
    end(body);
    expect(await s.result).toEqual({ ok: false, error: MSG.dropped });
    expect(s.fake.calls).toHaveLength(1);
    expect(s.fallbacks).toBe(0);
  });

  it.each([
    [422, { detail: [{ loc: ['body', 'question'], msg: 'too short' }] }, MSG.invalid],
    [413, { detail: 'Request body too large' }, MSG.tooLarge],
    [503, { detail: 'Postgres unavailable' }, 'Postgres unavailable'],
  ])('shows a %i reply as /ask does, with no fallback', async (status, body, line) => {
    const s = await start();
    s.call.respond(status).body(body);
    expect(await s.result).toEqual({ ok: false, error: line });
    expect(s.fake.calls).toHaveLength(1);
  });

  it('says an unparsable error body cannot be read', async () => {
    const s = await start();
    s.call.respond(503).bodyText('<html>busy</html>');
    expect(await s.result).toEqual({ ok: false, error: MSG.unreadable });
  });
});

describe('askLive stopping', () => {
  it('makes no /ask call when the person aborts before the headers', async () => {
    const s = await start();
    s.controller.abort();
    await s.result;
    expect(s.call.aborted).toBe(true);
    expect(s.fake.calls).toHaveLength(1);
    expect(s.fallbacks).toBe(0);
  });

  it('hands over no step after an abort mid-stream', async () => {
    const s = await start();
    const body = s.call.respondStream(200);
    body.send(running('plan'));
    await stepsReach(s, 1);
    s.controller.abort();
    body.send(ended('plan', 900));
    await s.result;
    expect(s.steps).toHaveLength(1);
    expect(s.fake.calls).toHaveLength(1);
  });

  it('times out after the /ask limit with no fallback', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    const s = await start();
    vi.advanceTimersByTime(ASK_TIMEOUT_MS);
    expect(await s.result).toEqual({ ok: false, error: MSG.timeout });
    expect(s.call.aborted).toBe(true);
    expect(s.fake.calls).toHaveLength(1);
  });

  it('keeps the timer set while the body is read', async () => {
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    const s = await start();
    const body = s.call.respondStream(200);
    body.send(running('plan'));
    await stepsReach(s, 1);
    vi.advanceTimersByTime(ASK_TIMEOUT_MS);
    expect(await s.result).toEqual({ ok: false, error: MSG.timeout });
    expect(s.call.aborted).toBe(true);
  });

  it('checks the monotonic clock again when the answer completes', async () => {
    const s = await start();
    const body = s.call.respondStream(200);
    const began = performance.now();
    vi.spyOn(performance, 'now').mockReturnValue(began + ASK_TIMEOUT_MS + 1);
    body.send(frame('answer', REPLY));
    expect(await s.result).toEqual({ ok: false, error: MSG.timeout });
  });
});
