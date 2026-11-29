import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { FakeFetch } from '@/test/fakeFetch';
import { OK, renderLiveApp, renderRecordedApp } from '@/test/live';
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
  await renderRecordedApp();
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

  it.each([
    ['recorded', () => renderRecorded()],
    ['live', () => renderLive(OK)],
  ])('in %s mode gives every form field on the tabs an id or a name', async (_, renderMode) => {
    window.location.hash = '#flags';
    await renderMode();
    const unnamed = new Set<string>();
    let seen = 0;
    for (const name of ['Red flags', 'Data', 'Agent', 'Evidence']) {
      await userEvent.click(await screen.findByRole('tab', { name }));
      await waitFor(() => expect(document.querySelector('[role=tabpanel] *')).not.toBeNull());
      for (const f of document.querySelectorAll('input, select, textarea')) {
        seen += 1;
        if (!f.id && !f.getAttribute('name')) unnamed.add(f.outerHTML.slice(0, 80));
      }
    }
    expect(seen).toBeGreaterThan(0);
    expect([...unnamed]).toEqual([]);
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

  it('scrolls the chosen tab into view in the strip, which runs past the edge on a phone', async () => {
    const scrolled: { el: Element; opts: unknown }[] = [];
    const scrollIntoView = vi.fn(function (this: Element, opts: unknown) { scrolled.push({ el: this, opts }); });
    Object.defineProperty(Element.prototype, 'scrollIntoView', { value: scrollIntoView, configurable: true, writable: true });
    try {
      await renderRecorded();
      await userEvent.click(await screen.findByRole('tab', { name: 'Evidence' }));
      await waitFor(() => expect(scrolled.at(-1)?.el).toBe(screen.getByRole('tab', { name: 'Evidence' })));
      expect(scrolled.at(-1)?.opts).toMatchObject({ block: 'nearest', inline: 'nearest' });
    } finally {
      delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView;
    }
  });

  it('scrolls the tab named in the address into view on a direct load, with no click', async () => {
    const scrolled: Element[] = [];
    const scrollIntoView = vi.fn(function (this: Element) { scrolled.push(this); });
    Object.defineProperty(Element.prototype, 'scrollIntoView', { value: scrollIntoView, configurable: true, writable: true });
    window.location.hash = '#evidence';
    try {
      await renderRecorded();
      const evidence = await screen.findByRole('tab', { name: 'Evidence' });
      await waitFor(() => expect(scrolled).toContain(evidence));
    } finally {
      delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView;
    }
  });

  it('scrolls the chosen tab into view again once the web fonts have loaded and widened the tabs', async () => {
    const scrolled: Element[] = [];
    const scrollIntoView = vi.fn(function (this: Element) { scrolled.push(this); });
    Object.defineProperty(Element.prototype, 'scrollIntoView', { value: scrollIntoView, configurable: true, writable: true });
    let fontsLoaded = (): void => undefined;
    const ready = new Promise<void>((resolve) => { fontsLoaded = resolve; });
    Object.defineProperty(document, 'fonts', { value: { ready }, configurable: true });
    window.location.hash = '#evidence';
    try {
      await renderRecorded();
      const evidence = await screen.findByRole('tab', { name: 'Evidence' });
      await waitFor(() => expect(scrolled).toContain(evidence));
      const before = scrolled.length;
      await act(async () => { fontsLoaded(); await ready; });
      expect(scrolled.length).toBeGreaterThan(before);
      expect(scrolled.at(-1)).toBe(evidence);
    } finally {
      delete (Element.prototype as { scrollIntoView?: unknown }).scrollIntoView;
      delete (document as { fonts?: unknown }).fonts;
    }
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
