import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { installFakeFetch, type FakeFetch } from '@/test/fakeFetch';
import { App } from '@/app/App';
import { OK, renderLiveApp } from '@/test/live';
import type { HealthReply } from '@/lib/types';

const graphBroken = vi.hoisted(() => ({ on: false }));
vi.mock('@/tabs/Graph', () => ({
  default: () => {
    if (graphBroken.on) throw new Error('secret stack detail');
    return <div data-testid="graph-stub" />;
  },
}));
vi.mock('@/components/EChart', () => ({
  EChart: (p: { ariaLabel: string }) => <div role="img" aria-label={p.ariaLabel} />,
}));

const POSTGRES_DOWN: HealthReply = { status: 'degraded', components: { llm: 'up', qdrant: 'up', postgres: 'down' } };
const RECORDED_NOTE = 'Recorded answers: this page replays replies saved from the live system; it sends nothing.';
const SERVER_ERROR_STATUS = 503;

afterEach(() => {
  document.documentElement.removeAttribute('data-theme');
  window.localStorage.clear();
});

/** Answers every request after the health probe with a 503, so the tabs fall back to the snapshot. */
function failDashboardCalls(fake: FakeFetch): void {
  void (async () => {
    for (let n = 1; ; n++) {
      const call = await fake.call(n);
      call.respond(SERVER_ERROR_STATUS).body({ detail: 'Postgres unavailable' });
    }
  })();
}

async function renderLive(health: HealthReply): Promise<FakeFetch> {
  const fake = await renderLiveApp(health);
  failDashboardCalls(fake);
  return fake;
}

async function renderRecorded(): Promise<void> {
  const fake = installFakeFetch();
  render(<App />);
  (await fake.call(0)).fail();
}

describe('App modes', () => {
  it('a failed health probe shows the recorded badge and banner', async () => {
    await renderRecorded();
    await waitFor(() => expect(screen.getByTestId('mode-badge')).toHaveTextContent('Recorded snapshot'));
    const banner = await screen.findByText(/^Recorded snapshot: no local server answered/);
    expect(banner.closest('[role="status"]') ?? banner).toHaveAttribute('role', 'status');
  });

  it('a degraded health reply with postgres down is live and says so', async () => {
    await renderLive(POSTGRES_DOWN);
    await waitFor(() => expect(screen.getByTestId('mode-badge')).toHaveTextContent(`Live: ${window.location.host}`));
    expect(await screen.findByText('Postgres is down: dashboard panels show the recorded snapshot.')).toBeInTheDocument();
  });

  it('recorded mode never shows a question input on the Agent tab', async () => {
    window.location.hash = '#agent';
    await renderRecorded();
    expect(await screen.findByText(RECORDED_NOTE)).toBeInTheDocument();
    expect(screen.queryByRole('textbox', { name: 'Your question' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'Ask' })).toBeNull();
  });

  it('live mode shows the question input on the Agent tab', async () => {
    window.location.hash = '#agent';
    await renderLive(OK);
    expect(await screen.findByRole('textbox', { name: 'Your question' })).toBeInTheDocument();
    expect(screen.queryByText(RECORDED_NOTE)).toBeNull();
  });
});

describe('App navigation and theme', () => {
  it('clicking a tab sets the location hash', async () => {
    await renderRecorded();
    await userEvent.click(await screen.findByRole('tab', { name: 'Data' }));
    expect(window.location.hash).toBe('#data');
  });

  it('the theme button cycles system, light, dark, system', async () => {
    await renderRecorded();
    const user = userEvent.setup();
    await user.click(await screen.findByRole('button', { name: 'Theme: system' }));
    expect(await screen.findByRole('button', { name: 'Theme: light' })).toBeInTheDocument();
    expect(document.documentElement).toHaveAttribute('data-theme', 'light');
    await user.click(screen.getByRole('button', { name: 'Theme: light' }));
    expect(await screen.findByRole('button', { name: 'Theme: dark' })).toBeInTheDocument();
    expect(document.documentElement).toHaveAttribute('data-theme', 'dark');
    await user.click(screen.getByRole('button', { name: 'Theme: dark' }));
    expect(await screen.findByRole('button', { name: 'Theme: system' })).toBeInTheDocument();
    expect(document.documentElement).not.toHaveAttribute('data-theme');
  });
});

describe('App tab boundary', () => {
  it('a tab that throws shows one friendly line and leaves the other tabs working', async () => {
    const quiet = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    graphBroken.on = true;
    window.location.hash = '#graph';
    try {
      await renderRecorded();
      const alert = await screen.findByRole('alert');
      expect(alert).toHaveTextContent('The Knowledge graph tab could not be drawn. Reload the page to try again.');
      expect(screen.queryByText(/secret stack detail/)).toBeNull();
      await userEvent.click(screen.getByRole('tab', { name: 'Red flags' }));
      expect(await screen.findByRole('heading', { level: 1 })).toBeInTheDocument();
    } finally {
      graphBroken.on = false;
      quiet.mockRestore();
    }
  });
});
