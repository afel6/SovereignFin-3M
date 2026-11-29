import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useApp } from '@/app/context';
import { WRONG_SHAPES } from '@/test/askShapes';
import { type FakeCall, type FakeFetch } from '@/test/fakeFetch';
import { renderLiveApp } from '@/test/live';
import { holdMotionClock } from '@/test/motionClock';
import { reduceMotion } from '@/test/reducedMotion';
import { frame } from '@/test/sse';
import { MSG, RECORDED } from '@/lib/source';
import type { AskResponse, RecordedAnswer } from '@/lib/types';
import { AnswerCard, viewOfRecorded } from '@/tabs/agent/AnswerCard';
import RecordedList from '@/tabs/agent/RecordedList';
import { StreamRail, WaitingRail } from '@/tabs/agent/Trace';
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
const FS: unknown = await import('node:fs' as string);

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

  const crashing = WRONG_SHAPES.filter(([name]) => ['an object with none of the fields', 'null', 'a citation that is null', 'a chart with only its type', 'a trace step with no fields'].includes(name));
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
});

describe('Step rail width', () => {
  type Fs = { readFileSync: (path: string, encoding: 'utf8') => string };
  /** The declarations of the app.css rule for exactly `selector` (vitest hands CSS imports over empty). */
  const rule = (selector: string): string => {
    const css = (FS as Fs).readFileSync('src/styles/app.css', 'utf8');
    const at = css.indexOf(`${selector}{`);
    return at < 0 ? '' : css.slice(at + selector.length + 1, css.indexOf('}', at));
  };

  it('scrolls the rail sideways in its own row, so eight steps never widen a 400 px page', () => {
    expect(rule('.ag-steps').split(';')).toContain('overflow-x:auto');
  });

  it('lets the keyboard reach a recorded trace and a live stream rail, which may scroll', () => {
    render(<AnswerCard view={viewOfRecorded({ ...RECORDED.answers[0], trace: [{ step: 'plan', ms: 900, status: 'ok' }], not_recorded: [] })} />);
    expect(screen.getByRole('list', { name: 'Steps the agent took' })).toHaveAttribute('tabindex', '0');
    cleanup();
    render(<StreamRail steps={[{ step: 'plan', status: 'ok', ms: 900 }]} startedAt={null} />);
    expect(screen.getByRole('list', { name: 'Steps the agent has taken so far' })).toHaveAttribute('tabindex', '0');
  });
});
