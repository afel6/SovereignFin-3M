// @vitest-environment node
// The finance Console (frontend/finance-preview/index.html, built and committed) run in jsdom at three addresses:
// served by the local server (live), on GitHub Pages and from disk. fetch, the timers and the monotonic clock are
// fakes the test drives; a reply's headers and its body arrive separately.
import { readFileSync } from 'node:fs';
import { JSDOM } from 'jsdom';
import { afterEach, describe, expect, it } from 'vitest';
import { makeCall } from '../src/test/fakeFetch.ts';

const PAGE = readFileSync(new URL('../../finance-preview/index.html', import.meta.url), 'utf8');
const LIVE_URL = 'http://127.0.0.1:8020/finance';
const PAGES_URL = 'https://afel6.github.io/SovereignFin-3M/finance/';
const FILE_URL = 'file:///C:/repo/frontend/finance-preview/index.html';
const HEALTH = { status: 'degraded', components: { llm: 'up', qdrant: 'down', postgres: 'up' } };
const HEALTH_LIMIT_MS = 2000;
const ASK_LIMIT_MS = 95000;
const PREVIEW = 'Preview: figures read once from the demo database';
const MSG = {
  unreadable: 'The server sent a reply this page cannot read.',
  network: 'The local server did not answer.',
  timeout: 'The local server took too long to answer.',
  tooLarge: 'The question is too long for the server.',
  invalid: 'The server could not read the question.',
  internal: 'The server hit an internal error.',
  empty: 'Type a question first.',
  tooLong: 'Questions can be at most 2,000 characters.',
};
const REPLY = {
  answer: 'First line.', outcome: 'answered', citations: [], chart: null, route: [], latency_ms: 7140, mode: 'cloud', warnings: [],
};
const char = (code) => String.fromCodePoint(code);

const opened = [];
afterEach(() => { for (const dom of opened.splice(0)) dom.window.close(); });

/** Answers `call` with `status` and `headers`, then its body: a string as it is, anything else as JSON. */
function reply(call, status, body, headers) {
  const r = call.respond(status, headers);
  if (typeof body === 'string') r.bodyText(body); else r.body(body);
}
/** The JSON a request sent. */
const sent = (call) => JSON.parse(call.init.body);

/** Lets the page's promises and queued events run. */
async function flush() {
  for (let n = 0; n < 6; n++) await new Promise((r) => setImmediate(r));
}

/** The page at `url` with fake fetch, timers and clock; `calm` answers the reduced-motion query. */
function open(url, { calm = true, transition } = {}) {
  const calls = [], timers = [];
  let now = 0;
  const dom = new JSDOM(PAGE, {
    url, runScripts: 'dangerously', pretendToBeVisual: true,
    beforeParse(w) {
      w.matchMedia = () => ({ matches: calm, addEventListener() {}, removeEventListener() {} });
      w.Element.prototype.scrollIntoView = () => {};
      if (transition) w.document.startViewTransition = transition;
      w.setTimeout = (fn, ms = 0) => { timers.push({ fn, ms, due: now + ms, done: false }); return timers.length; };
      w.clearTimeout = (id) => { if (timers[id - 1]) timers[id - 1].done = true; };
      Object.defineProperty(w.performance, 'now', { configurable: true, value: () => now });
      w.fetch = (path, init) => {
        const { call, promise } = makeCall(String(path), init);
        calls.push(call);
        return promise;
      };
    },
  });
  opened.push(dom);
  const doc = dom.window.document;
  return {
    window: dom.window, doc, calls, timers,
    $: (sel) => doc.querySelector(sel),
    $$: (sel) => [...doc.querySelectorAll(sel)],
    /** Moves the clock; timers that fall due run. */
    async advance(ms) {
      await flush();
      now += ms;
      for (const t of timers) if (!t.done && t.due <= now) { t.done = true; t.fn(); }
      await flush();
    },
    /** Moves the monotonic clock only: no timer runs. */
    clock(ms) { now += ms; },
    async ask(text) {
      doc.getElementById('qq').value = text;
      doc.getElementById('askf').requestSubmit();
      await flush();
    },
    async go(hash) { dom.window.location.hash = hash; await flush(); },
    asks: () => calls.filter((c) => c.url === '/ask'),
    label: () => doc.querySelector('.preview').textContent,
  };
}

/** The page served by the local server, its health check answered with `health`. */
async function live(hash = '#/ask', health = HEALTH) {
  const page = open(LIVE_URL + hash);
  await flush();
  page.calls[0].respond(200).body(health);
  await flush();
  return page;
}

/** Sends `text` live and answers it with `status`, `body` and `headers`; returns the last turn. */
async function answered(page, text, status, body, headers) {
  await page.ask(text);
  reply(page.asks().at(-1), status, body, headers);
  await flush();
  return page.$$('.turn').at(-1);
}

describe('F1 live mode', () => {
  it('asks /health on its own address with a 2 s limit, then names the server in both labels', async () => {
    const page = open(LIVE_URL);
    await flush();
    expect(page.calls.map((c) => [c.url, c.init.method])).toEqual([['/health', 'GET']]);
    expect(page.timers.some((t) => t.ms === HEALTH_LIMIT_MS)).toBe(true);
    page.calls[0].respond(200).body({ status: 'ok', components: { llm: 'up', qdrant: 'up', postgres: 'up' } });
    await flush();
    expect(page.label()).toBe('Live: 127.0.0.1:8020 Back to the demo site');
    const sheet = page.$$('#sheet .foot').find((p) => p.querySelector('a'));
    expect(sheet.textContent.startsWith('Live: 127.0.0.1:8020 ')).toBe(true);
    expect(page.$('.preview a').getAttribute('href')).toBe('https://afel6.github.io/SovereignFin-3M/');
  });

  it('takes a degraded reply as live: the app page accepts it', async () => {
    const page = await live('#/overview');
    expect(page.label().startsWith('Live: ')).toBe(true);
  });

  const notHealth = [
    ['another status word', 200, { ...HEALTH, status: 'fine' }],
    ['no components', 200, { status: 'ok' }],
    ['a component missing', 200, { status: 'ok', components: { llm: 'up', qdrant: 'up' } }],
    ['a component in another state', 200, { status: 'ok', components: { llm: 'up', qdrant: 'up', postgres: 'slow' } }],
    ['a list', 200, [HEALTH]],
    ['a health body with status 503', 503, HEALTH],
    ['a body that is not JSON', 200, '<html>'],
  ];
  it.each(notHealth)('stays offline for %s', async (_, status, body) => {
    const other = open(LIVE_URL);
    await flush();
    reply(other.calls[0], status, body);
    await flush();
    expect(other.label().startsWith(PREVIEW)).toBe(true);
  });

  it('stays offline when the server does not answer', async () => {
    const page = open(LIVE_URL);
    await flush();
    page.calls[0].fail();
    await flush();
    expect(page.label().startsWith(PREVIEW)).toBe(true);
  });

  it('stays offline when the health body is still out at 2 s', async () => {
    const page = open(LIVE_URL);
    await flush();
    const late = page.calls[0].respond(200);
    await page.advance(HEALTH_LIMIT_MS);
    expect(page.calls[0].aborted).toBe(true);
    late.body(HEALTH);
    await flush();
    expect(page.label().startsWith(PREVIEW)).toBe(true);
  });

  it('stays offline when the health reply completes after 2 s on the monotonic clock', async () => {
    const page = open(LIVE_URL);
    await flush();
    page.clock(HEALTH_LIMIT_MS + 1);
    page.calls[0].respond(200).body(HEALTH);
    await flush();
    expect(page.label().startsWith(PREVIEW)).toBe(true);
  });

  it.each([[PAGES_URL], [FILE_URL]])('at %s asks no server', async (url) => {
    const page = open(url);
    await flush();
    expect(page.calls).toEqual([]);
    expect(page.label().startsWith(PREVIEW)).toBe(true);
  });

  it('asks at a host that only contains github.io', async () => {
    const page = open('https://github.io.example.org/finance');
    await flush();
    expect(page.calls.map((c) => c.url)).toEqual(['/health']);
  });
});

describe('F2 free questions to the agent', () => {
  it('posts the trimmed question as JSON with one thread per conversation', async () => {
    const page = await live();
    await answered(page, '  Which vendors does Peloton pay late?\n', 200, REPLY);
    await answered(page, 'And Hilton?', 200, REPLY);
    const [first, second] = page.asks();
    expect(first.init.method).toBe('POST');
    expect(first.init.headers).toEqual({ 'Content-Type': 'application/json' });
    expect(Object.keys(sent(first))).toEqual(['question', 'thread_id']);
    expect(sent(first).question).toBe('Which vendors does Peloton pay late?');
    expect(sent(first).thread_id).toMatch(/^[A-Za-z0-9_-]{1,64}$/);
    expect(sent(second).thread_id).toBe(sent(first).thread_id);
    page.$('[data-new]').click();
    await flush();
    await page.ask('A new start');
    expect(sent(page.asks()[2]).thread_id).not.toBe(sent(first).thread_id);
  });

  it('refuses an empty and an over-long question in the page and keeps the text', async () => {
    const page = await live();
    await page.ask(` \t${char(0x3000)}`);
    expect(page.$('#qerr').textContent).toBe(MSG.empty);
    await page.ask('x'.repeat(2001));
    expect(page.$('#qerr').textContent).toBe(MSG.tooLong);
    expect(page.$('#qq').value).toHaveLength(2001);
    expect(page.asks()).toEqual([]);
  });

  it('checks as the server does: code points, Unicode white space, a BOM kept', async () => {
    const page = await live();
    const emoji = char(0x1f600);
    await page.ask(emoji.repeat(2001));
    expect(page.$('#qerr').textContent).toBe(MSG.tooLong);
    for (const q of ['x'.repeat(2000), emoji.repeat(2000), char(0xfeff), `${char(0x85)}hi${char(0x85)}`]) await page.ask(q);
    expect(page.asks().map((c) => sent(c).question)).toEqual(['x'.repeat(2000), emoji.repeat(2000), char(0xfeff), 'hi']);
  });

  it('sends a starter chip to the agent and shows the busy card meanwhile', async () => {
    const page = await live();
    page.$('.hello .chip').click();
    await flush();
    expect(page.asks().map((c) => sent(c).question)).toEqual(['Who are NIKE’s largest vendors?']);
    expect(page.$('.turn .ans.busy').textContent).toBe('Checking the sources…');
    expect(page.$('.hello .other button')).toBeNull();
  });

  it('waits for the health check before it decides where a question goes, and sends the text it was sent with', async () => {
    const page = open(LIVE_URL + '#/ask');
    await flush();
    await page.ask('Who pays late?');
    expect(page.asks()).toEqual([]);
    expect(page.$('.ans.free')).toBeNull();
    page.$('#qq').value = 'half a follow';
    page.calls[0].respond(200).body(HEALTH);
    await flush();
    expect(page.asks().map((c) => sent(c).question)).toEqual(['Who pays late?']);
    expect(page.$('#qq').value).toBe('half a follow');
  });

  it('sends a question sent twice during the health check once, and clears the box', async () => {
    const page = open(LIVE_URL + '#/ask');
    await flush();
    await page.ask('Who pays late?');
    page.$('#askf').requestSubmit();
    await flush();
    page.calls[0].respond(200).body(HEALTH);
    await flush();
    expect(page.asks().map((c) => sent(c).question)).toEqual(['Who pays late?']);
    expect(page.$('#qq').value).toBe('');
  });

  it('sends the same question again once the first has gone out, before and after its answer', async () => {
    const page = await live();
    await page.ask('Who pays late?');
    await page.ask('Who pays late?');
    reply(page.asks()[0], 200, REPLY);
    await flush();
    await page.ask('Who pays late?');
    expect(page.asks().map((c) => sent(c).question)).toEqual(['Who pays late?', 'Who pays late?', 'Who pays late?']);
  });

  it('draws the reply escaped, in paragraphs, with sources, places looked in and its time', async () => {
    const page = await live();
    const turn = await answered(page, 'q', 200, {
      ...REPLY,
      answer: 'A <b>bold</b> & claim.\n\nSecond part.',
      citations: [{ id: 'a', source: 'sql', ticker: null, text: 'Named query <late>' }, { id: 'b', source: 'rag', ticker: 'NKE', text: 'https://www.sec.gov/x?a=1&b=2' },
        { id: 'c', source: 'rag', ticker: null, text: 'http://example.org/plain' }, { id: 'd', source: 'rag', ticker: null, text: 'javascript:alert(1)' }],
      route: ['sql', 'anomaly', 'kg', 'rag', 'web', 'toString'],
    });
    expect(turn.querySelectorAll('.txt p')).toHaveLength(2);
    expect(turn.querySelector('.txt p').textContent).toBe('A <b>bold</b> & claim.');
    expect(turn.querySelector('.txt b')).toBeNull();
    expect(turn.querySelector('.tag')).toBeNull();
    const cites = [...turn.querySelectorAll('.cites li')];
    expect(cites.map((li) => li.textContent)).toEqual(['Named query <late>', 'https://www.sec.gov/x?a=1&b=2', 'http://example.org/plain', 'javascript:alert(1)']);
    expect(cites.map((li) => li.querySelector('a')?.getAttribute('href') ?? null)).toEqual([null, 'https://www.sec.gov/x?a=1&b=2', null, null]);
    const looked = [...turn.querySelectorAll('.src')].find((s) => s.querySelector('h3').textContent === 'Looked in');
    expect([...looked.querySelectorAll('.sc')].map((s) => s.textContent)).toEqual([
      'Payments database synthetic demo', 'Unusual-invoice check synthetic demo', 'Knowledge graph synthetic demo', '10-K filing real filing', 'web', 'toString']);
    expect(turn.querySelector('.took').textContent).toBe('Answered in 7.1 s');
  });

  it('keeps markup and script addresses in server text inert, when drawn and when the page is drawn again', async () => {
    const XSS = '<img src=x onerror=alert(1)>', BREAKOUT = 'https://example.org/" onmouseover="alert(1)';
    const SCRIPTED = ['javascript:alert(1)', 'JavaScript:alert(1)', ' javascript:alert(1)', 'java\tscript:alert(1)', 'data:text/html,<script>alert(1)</script>'];
    const cites = [XSS, BREAKOUT, ...SCRIPTED];
    const page = await live();
    await answered(page, 'q', 200, {
      ...REPLY, answer: `Before ${XSS} after.`, route: [XSS],
      citations: cites.map((text, n) => ({ id: String(n), source: 'rag', ticker: null, text })),
      chart: { chart_type: 'bar', title: XSS, x_field: 'v', y_fields: ['n'], data: [{ v: XSS, n: 1 }] },
    });
    await answered(page, 'q2', 503, { detail: XSS });
    let shown = null;
    for (const draw of ['drawn', 'drawn again']) {
      if (draw === 'drawn again') await page.go('#/ask?t=light');
      const [ok, failed] = page.$$('.turn');
      expect(ok).not.toBe(shown);
      shown = ok;
      expect(page.$$('.turn img, .turn script')).toEqual([]);
      expect(page.$$('.turn *').flatMap((el) => el.getAttributeNames().filter((a) => a.startsWith('on')))).toEqual([]);
      expect(ok.querySelector('.txt p').textContent).toBe(`Before ${XSS} after.`);
      expect([...ok.querySelectorAll('.cites li')].map((li) => li.textContent)).toEqual(cites);
      const links = [...ok.querySelectorAll('.cites a')];
      expect(links.map((a) => [a.getAttribute('href'), a.getAttributeNames().sort()])).toEqual([[BREAKOUT, ['href', 'rel', 'target']]]);
      expect([ok.querySelector('.board.mini .hd'), ok.querySelector('.board.mini .lb'), ok.querySelector('.src .sc')].map((el) => el.textContent)).toEqual([XSS, XSS, XSS]);
      expect(failed.querySelector('.txt').textContent).toBe(XSS);
    }
  });

  it.each([['refused', 'Can’t help'], ['not_found', 'Not found'], ['clarify', 'One question back'], ['mystery', null]])(
    'tags outcome %s', async (outcome, tag) => {
      const page = await live();
      const turn = await answered(page, 'q', 200, { ...REPLY, outcome });
      expect(turn.querySelector('.tag')?.textContent ?? null).toBe(tag);
    });

  it('draws a simple bar chart with the kit bars, and links any other chart to the app page', async () => {
    const page = await live();
    const bar = { chart_type: 'bar', title: 'Late <by> vendor', x_field: 'v', y_fields: ['n'], data: [{ v: 'A', n: 4 }, { v: 'B', n: 2 }] };
    const turn = await answered(page, 'q', 200, { ...REPLY, chart: bar });
    expect(turn.querySelector('.board.mini .hd').textContent).toBe('Late <by> vendor');
    expect([...turn.querySelectorAll('.board.mini .row')].map((r) => [r.querySelector('.lb').textContent, r.querySelector('.vl').textContent])).toEqual([['A', '4'], ['B', '2']]);
    for (const chart of [{ ...bar, chart_type: 'line' }, { ...bar, y_fields: ['n', 'm'] }, { ...bar, data: [{ v: 'A', n: -1 }] }, { ...bar, data: [] }, { ...bar, x_field: null }]) {
      const other = await answered(page, 'q', 200, { ...REPLY, chart });
      expect(other.querySelector('.board.mini')).toBeNull();
      const link = [...other.querySelectorAll('a')].find((a) => a.textContent === 'See the chart on the app page');
      expect(link.getAttribute('href')).toBe('/app#agent');
    }
  });

  const statuses = [
    [413, {}, {}, MSG.tooLarge], [422, { detail: [] }, {}, MSG.invalid], [500, { detail: 'boom' }, {}, MSG.internal],
    [503, { detail: 'Postgres <down>' }, {}, 'Postgres <down>'],
    [503, { detail: 'Busy' }, { 'Retry-After': '30' }, 'Busy (try again in 30 seconds)'],
    [503, { detail: 'Busy' }, { 'Retry-After': '1' }, 'Busy (try again in 1 second)'],
    [503, { detail: 'Busy' }, { 'Retry-After': '1.5' }, 'Busy'], [503, { detail: 'Busy' }, { 'Retry-After': 'soon' }, 'Busy'],
    [404, { detail: 'Not here' }, { 'Retry-After': '5' }, 'Not here (try again in 5 seconds)'],
    [503, { detail: '' }, {}, ''], [503, {}, {}, MSG.unreadable], [404, { detail: 3 }, {}, MSG.unreadable], [418, {}, {}, 'The server answered with status 418.'],
    ...[200, 404, 413, 422, 500, 503].map((s) => [s, 'not json', {}, MSG.unreadable]),
  ];
  it.each(statuses)('status %s %j %j gives one line: %s', async (status, body, headers, line) => {
    const page = await live();
    const turn = await answered(page, 'q', status, body, headers);
    expect(turn.querySelector('.ans').getAttribute('role')).toBe('alert');
    expect(turn.querySelector('.txt').textContent).toBe(line);
    expect(turn.querySelector('[data-again]').textContent).toBe('Try again');
  });

  it('says the server did not answer, and Try again asks the same question again', async () => {
    const page = await live();
    await page.ask('Who pays late?');
    page.asks()[0].fail();
    await flush();
    expect(page.$('.turn .txt').textContent).toBe(MSG.network);
    page.$('[data-again]').click();
    await flush();
    expect(page.asks().map((c) => sent(c).question)).toEqual(['Who pays late?', 'Who pays late?']);
    expect(page.$$('.turn')).toHaveLength(1);
  });

  it('ends a question whose body is still out at the ask limit with the timeout line', async () => {
    const page = await live();
    await page.ask('q');
    expect(page.timers.some((t) => t.ms === ASK_LIMIT_MS)).toBe(true);
    page.asks()[0].respond(200);
    await page.advance(ASK_LIMIT_MS);
    expect(page.$('.turn .txt').textContent).toBe(MSG.timeout);
  });

  it('ends a reply that completes after the ask limit on the monotonic clock with the timeout line', async () => {
    const page = await live();
    await page.ask('q');
    page.clock(ASK_LIMIT_MS + 1);
    page.asks()[0].respond(200).body(REPLY);
    await flush();
    expect(page.$('.turn .txt').textContent).toBe(MSG.timeout);
  });

  it('drops a question still out when a new conversation starts: its late reply changes nothing', async () => {
    const page = await live();
    await page.ask('q');
    page.$('[data-new]').click();
    await flush();
    expect(page.asks()[0].aborted).toBe(true);
    expect(page.$('.hello')).not.toBeNull();
    expect(page.$('.took')).toBeNull();
  });

  it('puts each of two overlapping answers in its own turn, in any order', async () => {
    const page = await live();
    await page.ask('first');
    await page.ask('second');
    page.asks()[1].respond(200).body({ ...REPLY, answer: 'two' });
    await flush();
    page.asks()[0].respond(200).body({ ...REPLY, answer: 'one' });
    await flush();
    expect(page.$$('.turn').map((t) => [t.querySelector('.q').textContent, t.querySelector('.txt').textContent])).toEqual([['first', 'one'], ['second', 'two']]);
  });

  it('keeps a question being typed when an answer arrives', async () => {
    const page = await live();
    await page.ask('q');
    page.$('#qq').value = 'half a follow';
    page.asks()[0].respond(200).body(REPLY);
    await flush();
    expect(page.$('#qq').value).toBe('half a follow');
  });
});

describe('F3 offline', () => {
  it.each([[FILE_URL, '../web/dist/index.html#agent'], [PAGES_URL, '../app/#agent']])('at %s a free question gets the card that says how to ask it', async (url, agent) => {
    const page = open(url + '#/ask');
    await flush();
    await page.ask('What did Hershey spend on logistics?');
    await page.advance(0);
    const card = page.$('.turn .ans');
    expect(card.querySelector('.txt p').textContent).toBe('Free questions need the local server.');
    expect(card.querySelector('code').textContent).toBe('uv run --env-file .env python -m orchestrator');
    expect(card.querySelector('.txt a').getAttribute('href')).toBe('http://127.0.0.1:8000/finance');
    expect([...card.querySelectorAll('.chip')].map((c) => c.textContent)).toEqual([
      'Who are NIKE’s largest vendors?', 'Why were Peloton’s Irwin-Wallace invoices selected for review?', 'Which companies share vendors with Hilton?', 'What must we pay this week?']);
    expect(card.querySelector('.act a').getAttribute('href')).toBe(agent);
    expect(page.$('#say').textContent).toBe('Free questions need the local server.');
    expect(page.calls).toEqual([]);
  });

  it('labels a fixed answer as a recorded demo answer', async () => {
    const page = open(FILE_URL + '#/ask');
    await flush();
    page.$('.hello .chip').click();
    await page.advance(0);
    expect(page.$('.turn .rec').textContent).toBe('Recorded demo answer');
  });
});

describe('F4 the graph frame', () => {
  const frame = (page) => page.$('.gframe iframe');
  const full = (page) => page.$$('a').find((a) => a.textContent === 'Open the graph full screen');
  /** The full-screen link's address, target and rel. */
  const fullLink = (page) => ['href', 'target', 'rel'].map((name) => full(page).getAttribute(name));

  it.each([
    [FILE_URL, '#/graph', '../web/dist/index.html?view=graph&theme=dark#graph'],
    [FILE_URL, '#/graph?t=light', '../web/dist/index.html?view=graph&theme=light#graph'],
    [PAGES_URL, '#/graph', '../app/?view=graph&theme=dark#graph'],
    [PAGES_URL, '#/graph?t=light', '../app/?view=graph&theme=light#graph'],
  ])('at %s%s frames the graph-only view %s and opens it full screen in a new tab', async (url, hash, src) => {
    const page = open(url + hash);
    await flush();
    expect(frame(page).getAttribute('src')).toBe(src);
    expect(fullLink(page)).toEqual([src, '_blank', 'noopener']);
  });

  it('frames the view again in the theme the Console switches to', async () => {
    const page = open(PAGES_URL + '#/graph');
    await flush();
    page.$('#theme').click();
    await flush();
    expect(frame(page).getAttribute('src')).toBe('../app/?view=graph&theme=light#graph');
    expect(fullLink(page)).toEqual(['../app/?view=graph&theme=light#graph', '_blank', 'noopener']);
  });

  it('says what the graph does without calling it the app page’s', async () => {
    const page = open(PAGES_URL + '#/graph');
    await flush();
    expect(page.$('.lead p').textContent).toBe('Drag to move the graph, scroll to zoom and select a node for its details.');
  });

  it('served live, frames /app with the view once the health check answers, above the Hilton explainer', async () => {
    const page = open(LIVE_URL + '#/graph');
    await flush();
    expect(frame(page)).toBeNull();
    page.calls[0].respond(200).body(HEALTH);
    await flush();
    const f = frame(page), src = '/app?view=graph&theme=dark#graph';
    expect([f.getAttribute('src'), f.getAttribute('title'), f.getAttribute('loading')]).toEqual([src, 'Interactive knowledge graph', 'lazy']);
    expect(fullLink(page)).toEqual([src, '_blank', 'noopener']);
    const net = page.$('section.board.net');
    expect(f.compareDocumentPosition(net) & page.window.Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });
});

describe('F8 a skipped view transition', () => {
  it('lets an AbortError from `ready` pass and throws any other error', async () => {
    const handlers = [];
    const transition = (done) => { done(); return { ready: { catch: (h) => { handlers.push(h); } } }; };
    const page = open(FILE_URL + '#/overview', { calm: false, transition });
    await flush();
    await page.go('#/cash');
    expect(handlers).toHaveLength(1);
    expect(() => handlers[0](new page.window.DOMException('Transition was skipped', 'AbortError'))).not.toThrow();
    expect(() => handlers[0](new page.window.DOMException('Duplicate name', 'InvalidStateError'))).toThrow('Duplicate name');
  });
});
