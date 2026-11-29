import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useApp } from '@/app/context';
import { type FakeCall, type FakeFetch } from '@/test/fakeFetch';
import { renderLiveApp } from '@/test/live';
import type { AskResponse } from '@/lib/types';
import { WaitingRail } from '@/tabs/agent/Trace';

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

const frame = (event: string, data: unknown): string => `event: ${event}
data: ${JSON.stringify(data)}

`;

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
    vi.stubGlobal('matchMedia', (q: string) => ({
      matches: q === '(prefers-reduced-motion: reduce)',
      media: q,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
    }));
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
    body.send(frame('answer', { ...REPLY, answer: 'Late answer to the first.' }));
    const second = await fake.call(2);
    expect(second.url).toBe('/ask/stream');
    second.respondStream(200).send(frame('answer', { ...REPLY, answer: 'Answer to the second.' }));
    expect(await screen.findByText('Answer to the second.')).toBeInTheDocument();
    expect(screen.queryByText('Late answer to the first.')).toBeNull();
    expect(fake.calls.filter((c) => c.url === '/ask')).toHaveLength(0);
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
