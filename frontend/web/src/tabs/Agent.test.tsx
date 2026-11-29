import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useApp } from '@/app/context';
import { type FakeFetch } from '@/test/fakeFetch';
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

function askCall(fake: FakeFetch) {
  const call = fake.calls.find((c) => c.url.endsWith('/ask'));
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
    askCall(fake).respond(200).body(REPLY);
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
