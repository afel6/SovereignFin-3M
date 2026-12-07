import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

// The stand-in views show the height they are given; the 3D one stands for both on a wide screen.
vi.mock('@/lib/webgl', () => ({ hasWebGL: () => true }));
vi.mock('@/components/EChart', () => ({
  EChart: (p: { ariaLabel: string }) => <div role="img" aria-label={p.ariaLabel} />,
}));
vi.mock('@/tabs/graph/Graph3D', async () => {
  const { useEffect } = await import('react');
  return {
    default: (p: { height: number; onReady?: () => void }) => {
      useEffect(() => { p.onReady?.(); }, []);
      return <div data-testid="3d-view" data-height={String(p.height)} />;
    },
  };
});
vi.mock('@/tabs/graph/GraphFlat', async () => {
  const { useEffect } = await import('react');
  return {
    GraphFlat: (p: { height: number; onReady?: () => void }) => {
      useEffect(() => { p.onReady?.(); }, []);
      return <div data-testid="flat-view" data-height={String(p.height)} />;
    },
  };
});

import { App } from '@/app/App';
import { SNAPSHOT } from '@/lib/source';
import { installFakeFetch, type FakeFetch } from '@/test/fakeFetch';
import { OK } from '@/test/live';
import { atUrl } from '@/test/pageUrl';

const DISK = 'file:///C:/repo/frontend/web/dist/index.html';
const PAGES = 'https://afel6.github.io/SovereignFin-3M/app/';
const LIVE = 'http://127.0.0.1:8000/app';
const ELSEWHERE = 'http://localhost:8765/app/';
const SAVED_KEY = 'sf-theme';
const VENDOR = SNAPSHOT.kg.nodes.find((n) => n.type === 'vendor')!;
const SERVER_ERROR_STATUS = 503;
const MEASURED_PX = 432;
const NARROW_WIDTH = 700;
const realWidth = window.innerWidth;

afterEach(() => {
  document.documentElement.removeAttribute('data-theme');
  document.documentElement.removeAttribute('data-view');
  window.localStorage.clear();
  window.innerWidth = realWidth;
  vi.restoreAllMocks();
});

// Both views load lazily: load their modules once up front, so no test waits on a first import.
beforeAll(async () => {
  await Promise.all([import('@/tabs/graph/Graph3D'), import('@/tabs/graph/GraphFlat')]);
});

/** Answers the health probe with `ok` (true: the health reply, false: a network failure) and every later call with a
 * 503, so the graph falls back to the snapshot. */
function answerProbe(fake: FakeFetch, ok: boolean): void {
  void (async () => {
    const probe = await fake.call(0);
    if (ok) probe.respond(200).body(OK); else probe.fail();
    for (let n = 1; ; n++) (await fake.call(n)).respond(SERVER_ERROR_STATUS).body({ detail: 'Postgres unavailable' });
  })();
}

/** Renders the app at `url`; an http(s) address gets its probe answered with `live`. */
async function openAt(url: string, live = false): Promise<void> {
  const fake = installFakeFetch();
  render(<App />);
  if (!url.startsWith('file:') && !url.includes('.github.io')) answerProbe(fake, live);
  await screen.findByRole('textbox', { name: 'Find a node' });
}

async function pick(user: ReturnType<typeof userEvent.setup>, label: string): Promise<void> {
  await user.type(screen.getByRole('textbox', { name: 'Find a node' }), label);
  const hits = within(screen.getByRole('list', { name: 'Matching nodes' }));
  await user.click(hits.getAllByRole('button', { name: label })[0]!);
}

function askLink(): HTMLElement {
  return within(screen.getByRole('region', { name: 'Facts about this node' })).getByRole('link', { name: 'Ask the agent' });
}

describe('graph-only view', () => {
  it('shows the graph alone: no header, brand, tabs, mode badge, theme button, snapshot banner or footer', async () => {
    await atUrl(`${DISK}?view=graph#graph`, async () => {
      await openAt(DISK);
      expect(screen.queryByRole('banner')).toBeNull();
      expect(document.querySelector('.brand')).toBeNull();
      expect(screen.queryByRole('tablist')).toBeNull();
      expect(screen.queryByTestId('mode-badge')).toBeNull();
      expect(screen.queryByRole('button', { name: /^Theme/ })).toBeNull();
      expect(screen.queryByText(/Recorded snapshot/)).toBeNull();
      expect(screen.queryByRole('contentinfo')).toBeNull();
      expect(screen.getByRole('region', { name: 'Facts about this node' })).toBeInTheDocument();
      expect(document.documentElement).toHaveAttribute('data-view', 'graph');
    });
  });

  it.each([`${DISK}#graph`, `${DISK}#graph?view=graph`, `${DISK}?view=Graph#graph`])(
    'at %s shows the whole app with its header, tabs, badge, theme button and footer',
    async (url) => {
      await atUrl(url, async () => {
        render(<App />);
        expect(await screen.findByRole('tablist', { name: 'Sections' })).toBeInTheDocument();
        expect(screen.getByRole('banner')).toBeInTheDocument();
        expect(screen.getByTestId('mode-badge')).toHaveTextContent('Recorded snapshot');
        expect(screen.getByRole('button', { name: /^Theme/ })).toBeInTheDocument();
        expect(screen.getByRole('contentinfo')).toBeInTheDocument();
        expect(document.documentElement).not.toHaveAttribute('data-view');
      });
    },
  );
});

describe('graph-only view theme', () => {
  it.each(['dark', 'light'] as const)('takes theme=%s from the address over the saved theme, and saves nothing', async (theme) => {
    window.localStorage.setItem(SAVED_KEY, theme === 'dark' ? 'light' : 'dark');
    const saves = vi.spyOn(Storage.prototype, 'setItem');
    await atUrl(`${DISK}?view=graph&theme=${theme}#graph`, () => openAt(DISK));
    expect(document.documentElement).toHaveAttribute('data-theme', theme);
    expect(saves).not.toHaveBeenCalled();
    expect(window.localStorage.getItem(SAVED_KEY)).toBe(theme === 'dark' ? 'light' : 'dark');
  });

  it.each(['?view=graph', '?view=graph&theme=Light', '?view=graph&theme=system'])('at %s is dark', async (search) => {
    window.localStorage.setItem(SAVED_KEY, 'light');
    await atUrl(`${DISK}${search}#graph`, () => openAt(DISK));
    expect(document.documentElement).toHaveAttribute('data-theme', 'dark');
  });

  it('leaves the theme to the saved choice when the address has a theme but no view=graph', async () => {
    await atUrl(`${DISK}?theme=light#graph`, async () => {
      render(<App />);
      expect(await screen.findByRole('button', { name: 'Theme: system' })).toBeInTheDocument();
      expect(document.documentElement).not.toHaveAttribute('data-theme');
    });
  });
});

describe('graph-only view asks the Console', () => {
  it.each([
    ['from disk', `${DISK}?view=graph#graph`, false, '../../finance-preview/index.html#/ask?c=AAPL'],
    ['on GitHub Pages', `${PAGES}?view=graph#graph`, false, '../finance/#/ask?c=AAPL'],
    ['served by the live server', `${LIVE}?view=graph#graph`, true, '/finance#/ask?c=AAPL'],
    ['at an address whose health check failed', `${ELSEWHERE}?view=graph#graph`, false, '../finance/#/ask?c=AAPL'],
  ])('%s, opens the Ask page about a company in the top window', async (_, url, live, href) => {
    const user = userEvent.setup();
    await atUrl(url, async () => {
      await openAt(url, live);
      await pick(user, 'Apple Inc.');
      expect(askLink()).toHaveAttribute('href', href);
      expect(askLink()).toHaveAttribute('target', '_top');
      expect(screen.queryByRole('button', { name: 'Ask the agent' })).toBeNull();
    });
  });

  it('opens the Ask page about all entities for a node that is not a company', async () => {
    const user = userEvent.setup();
    await atUrl(`${PAGES}?view=graph#graph`, async () => {
      await openAt(PAGES);
      await pick(user, VENDOR.label);
      expect(askLink()).toHaveAttribute('href', '../finance/#/ask');
      expect(askLink()).toHaveAttribute('target', '_top');
    });
  });

  it("opens a company's drawer in the frame, whose ask link opens the Console's Ask page about it", async () => {
    const user = userEvent.setup();
    await atUrl(`${PAGES}?view=graph#graph`, async () => {
      await openAt(PAGES);
      await pick(user, 'Apple Inc.');
      await user.click(screen.getByRole('button', { name: 'Open company' }));
      const drawer = await screen.findByRole('dialog');
      const ask = await within(drawer).findByRole('link', { name: /^Ask the agent about / });
      expect(ask).toHaveAttribute('href', '../finance/#/ask?c=AAPL');
      expect(ask).toHaveAttribute('target', '_top');
    });
  });

  it.each([
    ['light', 'dark', '../finance/#/ask?c=AAPL&t=light'],
    ['dark', 'light', '../finance/#/ask?c=AAPL'],
  ] as const)('at theme=%s (saved theme %s), opens the Ask page in that theme from the facts and the drawer', async (theme, saved, href) => {
    window.localStorage.setItem(SAVED_KEY, saved);
    const user = userEvent.setup();
    await atUrl(`${PAGES}?view=graph&theme=${theme}#graph`, async () => {
      await openAt(PAGES);
      await pick(user, 'Apple Inc.');
      expect(askLink()).toHaveAttribute('href', href);
      await user.click(screen.getByRole('button', { name: 'Open company' }));
      const drawer = await screen.findByRole('dialog');
      expect(await within(drawer).findByRole('link', { name: /^Ask the agent about / })).toHaveAttribute('href', href);
    });
  });

  it('at theme=light, opens the Ask page about all entities in the light theme for a node that is not a company', async () => {
    const user = userEvent.setup();
    await atUrl(`${PAGES}?view=graph&theme=light#graph`, async () => {
      await openAt(PAGES);
      await pick(user, VENDOR.label);
      expect(askLink()).toHaveAttribute('href', '../finance/#/ask?t=light');
    });
  });
});

describe('graph-only view height', () => {
  /** A ResizeObserver that reports every observed box at `height` high, as a browser's first notice does. */
  function measureAt(height: number): void {
    vi.stubGlobal('ResizeObserver', class {
      constructor(private readonly notify: ResizeObserverCallback) {}
      observe(el: Element): void {
        this.notify([{ target: el, contentRect: { height, width: 900 } } as unknown as ResizeObserverEntry], this as unknown as ResizeObserver);
      }
      unobserve(): void {}
      disconnect(): void {}
    });
  }

  it('draws the graph as high as the room the view leaves it', async () => {
    measureAt(MEASURED_PX);
    await atUrl(`${DISK}?view=graph#graph`, () => openAt(DISK));
    expect(await screen.findByTestId('3d-view')).toHaveAttribute('data-height', String(MEASURED_PX));
  });

  it('keeps the phone height under 760 px wide, where the panels stack', async () => {
    measureAt(MEASURED_PX);
    window.innerWidth = NARROW_WIDTH;
    await atUrl(`${DISK}?view=graph#graph`, () => openAt(DISK));
    expect(await screen.findByTestId('flat-view')).toHaveAttribute('data-height', '300');
  });

  it('keeps the whole app at its own height', async () => {
    measureAt(MEASURED_PX);
    await atUrl(`${DISK}#graph`, async () => {
      render(<App />);
      expect(await screen.findByTestId('3d-view')).toHaveAttribute('data-height', '560');
    });
  });
});
