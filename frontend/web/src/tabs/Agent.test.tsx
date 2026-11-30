import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useApp } from '@/app/context';
import { WRONG_SHAPES } from '@/test/askShapes';
import { type FakeCall, type FakeFetch } from '@/test/fakeFetch';
import { renderLiveApp } from '@/test/live';
import { holdMotionClock } from '@/test/motionClock';
import { reduceMotion } from '@/test/reducedMotion';
import { frame } from '@/test/sse';
import { MSG, RECORDED, SNAPSHOT } from '@/lib/source';
import type { AskResponse, RecordedAnswer, Source } from '@/lib/types';
import { AnswerCard, viewOfRecorded, viewOfReply } from '@/tabs/agent/AnswerCard';
import RecordedList from '@/tabs/agent/RecordedList';
import { companiesIn } from '@/tabs/agent/useRecordedPrefill';
import { StreamRail, WaitingRail } from '@/tabs/agent/Trace';
import { questionFor } from '@/tabs/graph/FactsPanel';
import { readSource } from '@/test/readSource';
import { renderInApp } from '@/test/renderInApp';

vi.mock('@/tabs/Graph', () => ({ default: () => <div /> }));
vi.mock('@/components/CompanyDrawer', () => ({
  CompanyDrawer: () => {
    const { askAgent } = useApp();
    return <button type="button" onClick={() => askAgent('What is in the prefill?')}>Prefill the agent</button>;
  },
}));

const REPLY: AskResponse = {
  answer: 'The answer survives a tab switch.',
  outcome: 'answered',
  citations: [],
  chart: null,
  route: [],
  latency_ms: 5,
  mode: 'cloud',
  warnings: [],
};
const NOT_FOUND = 'The requested call was not made';

afterEach(() => {
  document.documentElement.removeAttribute('data-theme');
  window.localStorage.clear();
});

async function renderLiveAgent(): Promise<FakeFetch> {
  window.location.hash = '#agent';
  const fake = await renderLiveApp();
  await screen.findByRole('textbox', { name: 'Your question' });
  return fake;
}

function askCall(fake: FakeFetch, path = '/ask/stream'): FakeCall {
  const call = fake.calls.find((c) => c.url === path);
  if (!call) throw new Error(NOT_FOUND);
  return call;
}

describe('Agent tab kept alive', () => {
  it('a reply that arrives while another tab is open fills its card on return', async () => {
    const user = userEvent.setup();
    const fake = await renderLiveAgent();
    await user.type(screen.getByRole('textbox', { name: 'Your question' }), 'Why is it so?');
    await user.click(screen.getByRole('button', { name: 'Ask' }));
    await user.click(screen.getByRole('tab', { name: 'Evidence' }));
    expect(askCall(fake).aborted).toBe(false);
    askCall(fake).respondStream(200).send(frame('answer', REPLY));
    await user.click(screen.getByRole('tab', { name: 'Agent' }));
    expect(await screen.findByText(REPLY.answer)).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 4, name: 'Why is it so?' })).toBeInTheDocument();
  });

  it('a prefill is applied once, not again when the person returns to the tab', async () => {
    const user = userEvent.setup();
    await renderLiveAgent();
    await user.click(screen.getByRole('button', { name: 'Prefill the agent' }));
    const box = await screen.findByRole('textbox', { name: 'Your question' });
    expect(box).toHaveValue('What is in the prefill?');
    await user.clear(box);
    await user.type(box, 'my own words');
    await user.click(screen.getByRole('tab', { name: 'Data' }));
    await user.click(screen.getByRole('tab', { name: 'Agent' }));
    expect(screen.getByRole('textbox', { name: 'Your question' })).toHaveValue('my own words');
  });
});

describe('WaitingRail under reduced motion', () => {
  it('draws the rail still and keeps the elapsed seconds', () => {
    reduceMotion();
    render(<WaitingRail startedAt={performance.now()} />);
    expect(screen.getByText(/Waiting for the agent: \d+\.\d s/)).toBeInTheDocument();
    const pulses = document.querySelectorAll('li[data-slot] > span[aria-hidden="true"]');
    expect(pulses).toHaveLength(0);
  });

  it('pulses the rail when motion is allowed', () => {
    render(<WaitingRail startedAt={performance.now()} />);
    expect(document.querySelectorAll('li[data-slot] > span[aria-hidden="true"]')).toHaveLength(8);
  });
});

async function ask(user: ReturnType<typeof userEvent.setup>, question: string): Promise<void> {
  const box = screen.getByRole('textbox', { name: 'Your question' });
  await user.clear(box);
  await user.type(box, question);
  await user.click(screen.getByRole('button', { name: 'Ask' }));
}

const stepList = () => screen.findByRole('list', { name: 'Steps the agent has taken so far' });

/** A step that started but never ended, on a card that has finished: hollow, no pulse, worded as not finished. */
function expectNotFinished(step: string): void {
  const item = document.querySelector<HTMLElement>(`ol.ag-steps li[data-step="${step}"]`)!;
  expect(item).not.toBeNull();
  expect(within(item).getByText('not finished')).toBeInTheDocument();
  expect(within(item).queryByText('running')).toBeNull();
  expect(item.querySelectorAll('span[aria-hidden="true"]')).toHaveLength(0);
  expect(item.style.borderTopStyle).toBe('dashed');
}

describe('Agent tab live stream', () => {
  it('lights each step when its event arrives, with its real ms, and shows no step the server did not send', async () => {
    const user = userEvent.setup();
    const fake = await renderLiveAgent();
    await ask(user, 'Which vendors does Apple pay late?');
    const body = (await fake.call(1)).respondStream(200, { 'content-type': 'text/event-stream' });
    body.send(frame('step', { step: 'plan', status: 'running' }));
    const list = await stepList();
    expect(await within(list).findByText('running')).toBeInTheDocument();
    expect(within(list).getAllByRole('listitem')).toHaveLength(1);
    expect(screen.queryByText('rag')).toBeNull();
    body.send(frame('step', { step: 'plan', status: 'ok', ms: 912 }));
    expect(await within(list).findByText('912 ms')).toBeInTheDocument();
    body.send(frame('step', { step: 'sql', status: 'running' }));
    expect(await within(list).findByText('sql')).toBeInTheDocument();
    expect(within(list).getAllByRole('listitem').map((li) => li.dataset.step)).toEqual(['plan', 'sql']);
    expect(document.querySelectorAll('li[data-slot]')).toHaveLength(0);
  });

  it('shows the answer from the final answer event, its trace included', async () => {
    const user = userEvent.setup();
    const fake = await renderLiveAgent();
    await ask(user, 'What did Apple pay?');
    const body = (await fake.call(1)).respondStream(200);
    const reply = { ...REPLY, answer: 'Apple paid 3 vendors.', trace: [{ step: 'plan', ms: 912, status: 'ok' }] };
    body.send(frame('step', { step: 'plan', status: 'ok', ms: 912 }) + frame('answer', reply));
    expect(await screen.findByText('Apple paid 3 vendors.')).toBeInTheDocument();
    const trace = screen.getByRole('list', { name: 'Steps the agent took' });
    expect(within(trace).getByText('912 ms')).toBeInTheDocument();
  });

  it('shows the error event detail as plain text', async () => {
    const user = userEvent.setup();
    const fake = await renderLiveAgent();
    await ask(user, 'Why?');
    const detail = '<b>LLM unavailable</b> & retry';
    (await fake.call(1)).respondStream(200).send(frame('step', { step: 'plan', status: 'running' }) + frame('error', { detail }));
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(detail);
    expect(alert.querySelector('b')).toBeNull();
    expectNotFinished('plan');
  });

  it('falls back to POST /ask when the stream route is missing, waiting on the whole-reply rail', async () => {
    const user = userEvent.setup();
    const fake = await renderLiveAgent();
    await ask(user, 'Old server?');
    (await fake.call(1)).respond(404).body({ detail: 'Not Found' });
    const call = await fake.call(2);
    expect(call.url).toBe('/ask');
    expect(await screen.findByRole('list', { name: 'Steps the agent will take, waiting for its reply' })).toBeInTheDocument();
    call.respond(200).body({ ...REPLY, answer: 'From the whole reply.' });
    expect(await screen.findByText('From the whole reply.')).toBeInTheDocument();
  });

  it('aborts the running question when a new one is asked; its late events change nothing', async () => {
    const user = userEvent.setup();
    const fake = await renderLiveAgent();
    await ask(user, 'First question?');
    const first = await fake.call(1);
    const body = first.respondStream(200);
    body.send(frame('step', { step: 'plan', status: 'running' }));
    await stepList();
    await ask(user, 'Second question?');
    expect(first.aborted).toBe(true);
    expect(await screen.findByText('Stopped: a newer question was asked.')).toBeInTheDocument();
    expectNotFinished('plan');
    body.send(frame('answer', { ...REPLY, answer: 'Late answer to the first.' }));
    const second = await fake.call(2);
    expect(second.url).toBe('/ask/stream');
    second.respondStream(200).send(frame('answer', { ...REPLY, answer: 'Answer to the second.' }));
    expect(await screen.findByText('Answer to the second.')).toBeInTheDocument();
    expect(screen.queryByText('Late answer to the first.')).toBeNull();
    expect(fake.calls.filter((c) => c.url === '/ask')).toHaveLength(0);
  });

  const CRASHING = ['an object with none of the fields', 'null', 'a citation that is null', 'a chart with only its type', 'a trace step with no fields'];
  const crashing = WRONG_SHAPES.filter(([name]) => CRASHING.includes(name));
  it('finds every shape it names among the wrong shapes, so a renamed one is not skipped', () => {
    expect(crashing.map(([name]) => name)).toEqual(CRASHING);
  });
  it.each(crashing)('says only that card cannot be read for an answer of the wrong shape (%s); earlier cards stay', async (_, data) => {
    const user = userEvent.setup();
    const fake = await renderLiveAgent();
    await ask(user, 'First question?');
    (await fake.call(1)).respondStream(200).send(frame('answer', { ...REPLY, answer: 'The first answer.' }));
    expect(await screen.findByText('The first answer.')).toBeInTheDocument();
    await ask(user, 'Second question?');
    (await fake.call(2)).respondStream(200).send(frame('answer', data));
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(MSG.unreadable);
    expect(screen.getByText('The first answer.')).toBeInTheDocument();
    expect(screen.getByRole('heading', { level: 4, name: 'Second question?' })).toBeInTheDocument();
    expect(screen.queryByText(/could not be drawn/)).toBeNull();
    expect(screen.getByRole('textbox', { name: 'Your question' })).toBeInTheDocument();
  });

  it('aborts the stream when the tab unmounts', async () => {
    const user = userEvent.setup();
    const fake = await renderLiveAgent();
    await ask(user, 'Leaving soon?');
    const call = await fake.call(1);
    call.respondStream(200).send(frame('step', { step: 'plan', status: 'running' }));
    await stepList();
    cleanup();
    expect(call.aborted).toBe(true);
  });
});

describe('Recorded answer trace', () => {
  const recorded: RecordedAnswer = {
    ...RECORDED.answers[0],
    trace: [{ step: 'plan', ms: 900, status: 'ok' }, { step: 'rag', ms: 300, status: 'ok' }, { step: 'kg', ms: 0, status: 'skipped' }],
    not_recorded: [],
  };
  const bars = () => [...document.querySelectorAll<HTMLElement>('ol.ag-steps li > span[aria-hidden="true"]')];
  /** Well past the trace draw's 600 ms. */
  const PAST_REVEAL_MS = 3000;

  it('shows a recorded trace complete at rest and replays it, under its own label, on request', async () => {
    const clock = holdMotionClock();
    const user = userEvent.setup();
    render(<AnswerCard view={viewOfRecorded(recorded)} />);
    expect(bars()).toHaveLength(2);
    for (const bar of bars()) expect(bar.style.transform).not.toContain('scaleX(0)');
    expect(screen.queryByText('Replay of a recorded run')).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Replay the trace' }));
    expect(screen.getByText('Replay of a recorded run')).toBeInTheDocument();
    // With the clock held, the draw stands at its start: every bar from its left edge, none drawn yet.
    for (const bar of bars()) expect(bar.style.transform).toBe('scaleX(0)');
    expect(within(screen.getByRole('list', { name: 'Steps the agent took' })).getByText('900 ms')).toBeInTheDocument();
    await clock.advance(PAST_REVEAL_MS);
    for (const bar of bars()) expect(bar.style.transform).not.toContain('scaleX(0');
  });

  it('offers the replay on a shipped recorded answer, with the times it was recorded with', () => {
    const shipped = RECORDED.answers.find((a) => (a.trace?.length ?? 0) > 0);
    expect(shipped).toBeDefined();
    expect(shipped!.not_recorded).not.toContain('trace');
    render(<AnswerCard view={viewOfRecorded(shipped!)} />);
    expect(screen.getByRole('button', { name: 'Replay the trace' })).toBeInTheDocument();
    const list = screen.getByRole('list', { name: 'Steps the agent took' });
    const ran = shipped!.trace!.filter((t) => t.status === 'ok');
    for (const t of ran) expect(within(list).getAllByText(`${t.ms} ms`).length).toBeGreaterThan(0);
  });

  it('offers no replay for an answer whose trace was not recorded', () => {
    const plain = RECORDED.answers.find((a) => a.not_recorded.includes('trace'))!;
    render(<AnswerCard view={viewOfRecorded(plain)} />);
    expect(screen.getByText('No step trace was recorded for this answer.')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Replay the trace' })).toBeNull();
  });

  it('offers no replay under reduced motion: the trace stays at rest', () => {
    reduceMotion();
    render(<AnswerCard view={viewOfRecorded(recorded)} />);
    expect(bars()).toHaveLength(2);
    expect(screen.queryByRole('button', { name: 'Replay the trace' })).toBeNull();
  });
});

describe('Recorded answer picker', () => {
  const listed = (): string[] => {
    const panel = screen.getByRole('heading', { name: 'Questions' }).closest('section')!;
    return [...panel.querySelectorAll('.ag-list button')].map((b) => b.textContent ?? '');
  };
  const questionsOf = (pick: (a: RecordedAnswer) => boolean): string[] => RECORDED.answers.filter(pick).map((a) => a.question);

  it('lists the questions of the group chosen, of every kind, then only those of the kind chosen', async () => {
    const user = userEvent.setup();
    renderInApp(<RecordedList />);
    expect(listed()).toEqual(questionsOf((a) => a.group === 'sample'));
    await user.selectOptions(screen.getByRole('combobox', { name: /Group/ }), 'Benchmark');
    expect(listed()).toEqual(questionsOf((a) => a.group === 'benchmark'));
    await user.selectOptions(screen.getByRole('combobox', { name: /Kind/ }), 'sql');
    expect(listed()).toEqual(questionsOf((a) => a.group === 'benchmark' && a.kind === 'sql'));
  });

  it('shows the answer to the question picked, marks it chosen and moves focus to its title', async () => {
    const user = userEvent.setup();
    renderInApp(<RecordedList />);
    const [, second] = RECORDED.answers.filter((a) => a.group === 'sample');
    const chip = screen.getByRole('button', { name: second.question });
    await user.click(chip);
    expect(chip).toHaveAttribute('aria-pressed', 'true');
    const title = screen.getByRole('heading', { level: 4, name: second.question });
    expect(title).toHaveFocus();
  });

  it('shows the recorded answer to a prefilled question, whatever its case and spaces, in its own group', async () => {
    const recorded = RECORDED.answers.find((a) => a.group === 'benchmark')!;
    renderInApp(<RecordedList />, { agentPrefill: { question: `  ${recorded.question.toUpperCase()} `, seq: 1 } });
    const title = await screen.findByRole('heading', { level: 4, name: recorded.question });
    expect(title).toHaveFocus();
    expect(screen.getByRole('combobox', { name: /Group/ })).toHaveValue('benchmark');
    expect(screen.queryByText(/No recorded answer for/)).toBeNull();
  });

  it('lists the recorded answers about the company a question it has no answer for names, once the names have loaded', async () => {
    const user = userEvent.setup();
    // The question the Knowledge graph tab hands over for a company node.
    const hilton = SNAPSHOT.kg.nodes.find((n) => n.type === 'company' && n.label === 'Hilton Worldwide Holdings Inc.')!;
    const question = questionFor(hilton);
    expect(question).toBe('Which companies share a vendor with Hilton Worldwide Holdings Inc.?');
    expect(RECORDED.answers.some((a) => a.question === question)).toBe(false);
    renderInApp(<RecordedList />, { agentPrefill: { question, seq: 1 } });
    const none = await screen.findByText(`No recorded answer for “${question}”.`, { exact: false });
    // A page opened from disk asks no server even while one runs: only the page the server sends at /app asks.
    expect(none).toHaveTextContent('Opened from the local server at /app, this tab sends questions to the agent.');
    const about = questionsOf((a) => a.ticker === 'HLT');
    // Among them the recorded knowledge-graph answer to the same question.
    expect(about).toContain(RECORDED.answers.find((a) => a.id === 'kg:shares_vendor_with:HLT:0')!.question);
    await waitFor(() => expect(listed()).toEqual(about));
    await user.click(screen.getByRole('button', { name: 'Show all recorded answers' }));
    expect(listed()).toEqual(questionsOf((a) => a.group === 'sample'));
    expect(screen.queryByText(/No recorded answer for/)).toBeNull();
  });

  it('finds a company by its ticker as a whole word or by its name without the legal suffix', () => {
    const names = new Map([['AAPL', 'Apple Inc.'], ['BRK.B', 'Berkshire Hathaway Inc.']]);
    expect([...companiesIn('Which vendors did apple pay late?', names)]).toEqual([['AAPL', 'apple']]);
    expect([...companiesIn('Is AAPL late?', names).keys()]).toEqual(['AAPL']);
    expect([...companiesIn('Is AAPLX late?', names).keys()]).toEqual([]);
    expect([...companiesIn('Show BRKXB', names).keys()]).toEqual([]);
    expect([...companiesIn('Show BRK.B', names).keys()]).toEqual(['BRK.B']);
  });
});

describe('Step rail width', () => {
  /** The declarations of the app.css rule for exactly `selector`. */
  const rule = (selector: string): string => {
    const css = readSource('src/styles/app.css');
    const at = css.indexOf(`${selector}{`);
    return at < 0 ? '' : css.slice(at + selector.length + 1, css.indexOf('}', at));
  };

  it('scrolls the rail sideways in its own row, so eight steps never widen a 400 px page', () => {
    expect(rule('.ag-steps').split(';')).toContain('overflow-x:auto');
  });

  it('shades the edge the steps run past, with covers in the card colour that hide the shade at the ends', () => {
    const background = rule('.ag-steps').split(';').find((d) => d.startsWith('background:')) ?? '';
    expect(background).toContain('linear-gradient(to right,var(--surface) 40%,transparent) left center/32px 100% no-repeat local');
    expect(background).toContain('linear-gradient(to left,var(--surface) 40%,transparent) right center/32px 100% no-repeat local');
    expect(background).toMatch(/radial-gradient\(farthest-side at 0 50%,[^;]*--ink-3[^;]*left center\/16px 100% no-repeat scroll/);
    expect(background).toMatch(/radial-gradient\(farthest-side at 100% 50%,[^;]*--ink-3[^;]*right center\/16px 100% no-repeat scroll/);
  });

  it('lets the keyboard reach a recorded trace and a live stream rail, which may scroll', () => {
    render(<AnswerCard view={viewOfRecorded({ ...RECORDED.answers[0], trace: [{ step: 'plan', ms: 900, status: 'ok' }], not_recorded: [] })} />);
    expect(screen.getByRole('list', { name: 'Steps the agent took' })).toHaveAttribute('tabindex', '0');
    cleanup();
    render(<StreamRail steps={[{ step: 'plan', status: 'ok', ms: 900 }]} startedAt={null} />);
    expect(screen.getByRole('list', { name: 'Steps the agent has taken so far' })).toHaveAttribute('tabindex', '0');
  });
});

describe('Answer card warnings', () => {
  // Every warning code the server can send, read from the server's own list.
  const SERVER_CODES = [...readSource('../../orchestrator/messages.py').matchAll(/^W_\w+ = "(\w+)"$/gm)].map((m) => m[1]);

  it('reads the server list', () => expect(SERVER_CODES).toContain('OTHER_COMPANY_PASSAGES_DROPPED'));

  const wordsOf = (code: string, route: Source[] = []): string => {
    render(<AnswerCard view={viewOfReply('Which companies share a vendor with Apple Inc.?', { ...REPLY, route, warnings: [code] })} />);
    return screen.getByText((_, el) => el?.tagName === 'P' && (el.textContent ?? '').includes(code)).textContent ?? '';
  };

  it.each(SERVER_CODES)('says what %s means in plain words, not only its code', (code) => {
    expect(wordsOf(code).replace(code, '').replace('Warning', '')).toMatch(/[a-z]{3,}/);
  });

  it('says no SQL query was run, not that the database was not asked: an anomaly route still reads it (orchestrator/routing.py)', () => {
    expect(readSource('../../orchestrator/routing.py')).toContain('kept = routes - {"sql"}');
    const words = wordsOf('NO_MATCHING_QUERY', ['anomaly']);
    expect(screen.getByText('Anomaly scores')).toBeInTheDocument();
    expect(words).toContain('no named database query fits this question, so no SQL query was run');
    expect(words).not.toMatch(/database was not asked/);
  });

  it('says the first companies named were kept, as many as the server keeps (orchestrator/entities.py MAX_TICKERS)', () => {
    const found = /^MAX_TICKERS = (\d+)$/m.exec(readSource('../../orchestrator/entities.py'));
    if (found === null) throw new Error('MAX_TICKERS not found in orchestrator/entities.py');
    const NUMBER_WORDS = ['no', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten'];
    const words = wordsOf('TOO_MANY_COMPANIES');
    expect(words).toContain(`only the first ${NUMBER_WORDS[Number(found[1])]} named were used`);
    expect(words).not.toMatch(/best/);
  });

  it('says the knowledge graph may be built but have files that do not match (atlas_kv KGNotBuiltError)', () => {
    expect(readSource('../../atlas_kv/api.py')).toMatch(/class KGNotBuiltError\(NotImplementedError\):\s+"""The knowledge-graph files are missing or do not match/);
    expect(wordsOf('KG_NOT_READY')).toContain('the knowledge graph is not built or its files do not match, so it gave no facts');
  });
});
