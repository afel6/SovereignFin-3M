import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { App } from '@/app/App';
import { fmt } from '@/lib/format';
import { SNAPSHOT } from '@/lib/source';
import { installFakeFetch, type FakeFetch } from '@/test/fakeFetch';
import { OK, renderLiveApp, renderRecordedApp } from '@/test/live';
import { atUrl } from '@/test/pageUrl';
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
  const SAVED = `${fmt.date(SNAPSHOT.generated_at.slice(0, 10))} (code ${SNAPSHOT.code_version}). The Agent tab replays recorded answers.`;
  const RECORDED_FOOTER = `Snapshot generated ${SNAPSHOT.generated_at} from code ${SNAPSHOT.code_version}.`;
  const RECORDED_TITLE = 'Every value on this page is read from the snapshot saved inside it.';
  const footer = (): string => screen.getByRole('contentinfo').textContent ?? '';
  const banner = (start: string) => screen.findByText((_, el) => el?.tagName === 'P' && (el.textContent ?? '').startsWith(start));

  async function expectRecorded(words: string): Promise<void> {
    const line = await banner('Recorded snapshot: ');
    expect(line).toHaveAttribute('role', 'status');
    expect(line).toHaveTextContent(`Recorded snapshot: ${words} ${SAVED}`);
    expect(screen.getByTestId('mode-badge')).toHaveTextContent('Recorded snapshot');
    expect(screen.getByTestId('mode-badge')).toHaveAttribute('title', RECORDED_TITLE);
    expect(footer()).toContain(RECORDED_FOOTER);
  }

  const CHECKING = /Checking for a server/;

  it('opened from a file, says it asks no server, and asks none', async () => {
    const fake = installFakeFetch();
    await atUrl('file:///C:/app/dist/index.html', async () => {
      render(<App />);
      // the snapshot from the first render: no wait for a probe that is never sent
      expect(screen.queryByText(CHECKING)).toBeNull();
      expect(screen.getByTestId('mode-badge')).toHaveTextContent('Recorded snapshot');
      await expectRecorded('opened from a file, this page asks no server and shows data saved on');
      expect(fake.calls).toHaveLength(0);
    });
  });

  it('on GitHub Pages, shows the snapshot from the first render and asks no server', async () => {
    const fake = installFakeFetch();
    await atUrl('https://afel6.github.io/SovereignFin-3M/app/', async () => {
      render(<App />);
      expect(screen.queryByText(CHECKING)).toBeNull();
      expect(screen.getByTestId('mode-badge')).toHaveTextContent('Recorded snapshot');
      await expectRecorded('this page did not come from the local server, and its address gave no health reply, so it shows data saved on');
      expect(fake.calls).toHaveLength(0);
    });
  });

  it('at a host that only contains github.io, still asks for /health first', async () => {
    const fake = installFakeFetch();
    await atUrl('https://github.io.example.org/app', async () => {
      render(<App />);
      expect(screen.getByText(CHECKING)).toBeInTheDocument();
      const probe = await fake.call(0);
      expect(probe.url).toBe('/health');
      probe.fail();
    });
  });

  it('at an address that is not the local server, says that address gave no health reply', async () => {
    await atUrl('https://example.org/app', async () => {
      const fake = await renderRecordedApp();
      await expectRecorded('this page did not come from the local server, and its address gave no health reply, so it shows data saved on');
      expect(fake.calls.map((c) => c.url)).toEqual(['/health']);
      expect(screen.queryByText(/local server answered/)).toBeNull();
    });
  });

  const LOCAL_WORDS = 'this local address gave no health reply, so this page shows data saved on';

  it('at a local address whose health probe fails, says that address gave no health reply', async () => {
    const fake = await renderRecordedApp();
    await expectRecorded(LOCAL_WORDS);
    expect(fake.calls.map((c) => c.url)).toEqual(['/health']);
  });

  // A local server that sends the page but has no /health of its own (a static file server, a dev server whose
  // proxy finds no API, one that sends the page for every path) answers the probe, just not with a health reply.
  it.each<[number, string]>([
    [404, '<html><body>Error response: File not found</body></html>'],
    [502, 'Bad Gateway'],
    [200, '<!doctype html><html><body>SovereignFin</body></html>'],
  ])('at a local address whose server answers /health with %i and no health reply, says that address gave no health reply, not that no server answered', async (status, text) => {
    const fake = installFakeFetch();
    render(<App />);
    (await fake.call(0)).respond(status).bodyText(text);
    await expectRecorded(LOCAL_WORDS);
    expect(fake.calls.map((c) => c.url)).toEqual(['/health']);
    expect(screen.queryByText(/no local server answered/)).toBeNull();
  });

  it('live with every source up shows no band and says the data is live', async () => {
    await renderLiveApp(OK);
    await waitFor(() => expect(screen.getByTestId('mode-badge')).toHaveTextContent(`Live: ${window.location.host}`));
    expect(screen.getByTestId('mode-badge')).toHaveAttribute('title', 'This page asks the local server on this machine for its data and answers.');
    expect(footer()).toBe('Live data from the local server on this machine. Numbers marked ✓ are recomputed by python verify.py.');
    expect(screen.queryByText(/^Recorded snapshot:|is down:/)).toBeNull();
  });

  it.each<[string, HealthReply['components'], string]>([
    ['qdrant', { llm: 'up', qdrant: 'down', postgres: 'up' }, 'Qdrant is down: questions about 10-K filings will fail.'],
    ['llm', { llm: 'down', qdrant: 'up', postgres: 'up' }, 'The language model is down: questions to the agent will fail.'],
  ])('live with only %s down says so in the band and keeps the live footer, without Postgres', async (_, components, band) => {
    await renderLiveApp({ status: 'degraded', components });
    expect(await screen.findByText(band)).toBeInTheDocument();
    expect(footer()).toBe('Live data from the local server on this machine. Numbers marked ✓ are recomputed by python verify.py.');
    expect(screen.queryByText(/Postgres is down/)).toBeNull();
  });

  it('live with postgres down says which panels show the snapshot, in the band and the footer', async () => {
    await renderLive(POSTGRES_DOWN);
    await waitFor(() => expect(screen.getByTestId('mode-badge')).toHaveTextContent(`Live: ${window.location.host}`));
    expect(await screen.findByText('Postgres is down: panels the server cannot fill from the database show the recorded snapshot.')).toBeInTheDocument();
    expect(footer()).toBe(
      'Live from the local server on this machine, but Postgres is down: panels the server cannot fill from the database'
      + ` show the snapshot generated ${SNAPSHOT.generated_at} from code ${SNAPSHOT.code_version}.`
      + ' Numbers marked ✓ are recomputed by python verify.py.',
    );
    expect(footer()).not.toContain('Live data from');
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

  /** Records the element each scrollIntoView call is made on (`mock.contexts`) over the stand-in setup.ts installs;
   * mockRestore puts that stand-in back for the rest of the file. */
  const recordScrolls = () => vi.spyOn(Element.prototype, 'scrollIntoView').mockImplementation(() => undefined);

  it('scrolls the chosen tab into view in the strip, which runs past the edge on a phone', async () => {
    const scrolls = recordScrolls();
    window.location.hash = '#evidence';
    try {
      await renderRecorded();
      const evidence = await screen.findByRole('tab', { name: 'Evidence' });
      await waitFor(() => expect(scrolls.mock.contexts.at(-1)).toBe(evidence));
      scrolls.mockClear();
      await userEvent.click(screen.getByRole('tab', { name: 'Data' }));
      await waitFor(() => expect(scrolls.mock.contexts.at(-1)).toBe(screen.getByRole('tab', { name: 'Data' })));
      expect(scrolls.mock.calls.at(-1)?.[0]).toMatchObject({ block: 'nearest', inline: 'nearest' });
    } finally {
      scrolls.mockRestore();
    }
  });

  it('scrolls the tab named in the address into view on a direct load, with no click', async () => {
    const scrolls = recordScrolls();
    window.location.hash = '#data';
    try {
      await renderRecorded();
      const data = await screen.findByRole('tab', { name: 'Data' });
      await waitFor(() => expect(scrolls.mock.contexts.at(-1)).toBe(data));
    } finally {
      scrolls.mockRestore();
    }
  });

  it('scrolls the chosen tab into view again once the web fonts have loaded and widened the tabs', async () => {
    const scrolls = recordScrolls();
    let fontsLoaded = (): void => undefined;
    const ready = new Promise<void>((resolve) => { fontsLoaded = resolve; });
    Object.defineProperty(document, 'fonts', { value: { ready }, configurable: true });
    window.location.hash = '#agent';
    try {
      await renderRecorded();
      const agent = await screen.findByRole('tab', { name: 'Agent' });
      await waitFor(() => expect(scrolls.mock.contexts.at(-1)).toBe(agent));
      scrolls.mockClear();
      await act(async () => { fontsLoaded(); await ready; });
      expect(scrolls.mock.contexts.at(-1)).toBe(agent);
    } finally {
      scrolls.mockRestore();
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
