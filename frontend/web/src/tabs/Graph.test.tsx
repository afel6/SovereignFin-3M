import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';

// Each stand-in view reports that it has drawn as soon as it mounts, unless a test holds the flat view back.
const views = vi.hoisted(() => ({ holdFlat: false, flatReady: null as (() => void) | null }));
vi.mock('@/lib/webgl', () => ({ hasWebGL: () => true }));
vi.mock('@/tabs/graph/Graph3D', async () => {
  const { useEffect } = await import('react');
  return {
    default: (p: { active: boolean; onReady?: () => void }) => {
      useEffect(() => { p.onReady?.(); }, []);
      return <div data-testid="3d-view" data-active={String(p.active)} />;
    },
  };
});
vi.mock('@/tabs/graph/GraphFlat', async () => {
  const { useEffect } = await import('react');
  return {
    GraphFlat: (p: { onReady?: () => void }) => {
      useEffect(() => {
        if (views.holdFlat) views.flatReady = () => p.onReady?.();
        else p.onReady?.();
      }, []);
      return <div data-testid="flat-view" />;
    },
  };
});

import { DEFAULT_RELATIONS, NOTE, buildGraph, factsOf } from '@/lib/graph';
import { SNAPSHOT } from '@/lib/source';
import { fmt } from '@/lib/format';
import Graph from '@/tabs/Graph';
import FactsPanel from '@/tabs/graph/FactsPanel';
import { FOCUS } from '@/test/graphFixture';
import { holdMotionClock } from '@/test/motionClock';
import { renderInApp } from '@/test/renderInApp';
import { reduceMotion } from '@/test/reducedMotion';

const kg = SNAPSHOT.kg;
const apple = kg.nodes.find((n) => n.label === 'Apple Inc.')!;
const realWidth = window.innerWidth;

function setup(width: number) {
  window.innerWidth = width;
  return renderInApp(<Graph active />).state;
}

async function pickApple(user: ReturnType<typeof userEvent.setup>) {
  await user.type(await screen.findByRole('textbox', { name: 'Find a node' }), 'Apple');
  const hits = await screen.findAllByText('Apple Inc.');
  await user.click(hits[0]!);
}

/** Well past the crossfade's base duration (240 ms). */
const PAST_FADE_MS = 2000;

// Both views load lazily: load their modules once up front, so no test waits on a first import.
beforeAll(async () => {
  await Promise.all([import('@/tabs/graph/Graph3D'), import('@/tabs/graph/GraphFlat')]);
});
beforeEach(() => { window.innerWidth = 1280; views.holdFlat = false; views.flatReady = null; });
afterEach(() => { window.innerWidth = realWidth; });

describe('Graph tab views', () => {
  it('shows the flat view with the narrow note on a phone width', async () => {
    setup(400);
    expect(await screen.findByTestId('flat-view')).toBeInTheDocument();
    expect(screen.getByText(NOTE.narrow)).toBeInTheDocument();
    expect(screen.queryByTestId('3d-view')).toBeNull();
  });

  it('loads the 3D view on a wide screen and crossfades to flat on request, the 3D view kept but hidden and paused', async () => {
    const clock = holdMotionClock();
    const user = userEvent.setup();
    setup(1280);
    const three = await screen.findByTestId('3d-view');
    expect(screen.queryByText(NOTE.narrow)).toBeNull();
    expect(screen.queryByTestId('flat-view')).toBeNull();
    await user.click(screen.getByRole('button', { name: 'Flat view' }));
    const flat = await screen.findByTestId('flat-view');
    expect(flat.closest('[data-view]')).not.toHaveAttribute('inert');
    expect(screen.getByTestId('3d-view')).toBe(three);
    const layer = three.closest('[data-view]')!;
    expect(layer).toHaveAttribute('inert');
    expect(layer).toHaveAttribute('aria-hidden', 'true');
    // The 3D view keeps drawing while it fades out, and pauses once the fade has ended.
    expect(three).toHaveAttribute('data-active', 'true');
    await clock.advance(PAST_FADE_MS);
    expect(three).toHaveAttribute('data-active', 'false');
  });

  it('keeps the 3D view in full until the flat view has drawn, then crossfades the two', async () => {
    views.holdFlat = true;
    const clock = holdMotionClock();
    const user = userEvent.setup();
    setup(1280);
    const three = await screen.findByTestId('3d-view');
    await user.click(screen.getByRole('button', { name: 'Flat view' }));
    const flat = await screen.findByTestId('flat-view');
    const opacity = (el: HTMLElement) => (el.closest('[data-view]') as HTMLElement).style.opacity;
    await clock.advance(PAST_FADE_MS);
    expect(opacity(flat)).toBe('0');
    expect(opacity(three)).toBe('1');
    expect(three).toHaveAttribute('data-active', 'true');
    act(() => views.flatReady!());
    await clock.advance(PAST_FADE_MS);
    expect(opacity(flat)).toBe('1');
    expect(opacity(three)).toBe('0');
    expect(three).toHaveAttribute('data-active', 'false');
  });

  it('resumes the kept 3D view before it fades back in', async () => {
    const clock = holdMotionClock();
    const user = userEvent.setup();
    setup(1280);
    const three = await screen.findByTestId('3d-view');
    await user.click(screen.getByRole('button', { name: 'Flat view' }));
    await screen.findByTestId('flat-view');
    await clock.advance(PAST_FADE_MS);
    expect(three).toHaveAttribute('data-active', 'false');
    await user.click(screen.getByRole('button', { name: '3D view' }));
    expect(three).toHaveAttribute('data-active', 'true');
    expect(three.closest('[data-view]')).not.toHaveAttribute('inert');
    expect(screen.getByTestId('flat-view').closest('[data-view]')).toHaveAttribute('inert');
  });

  it('never loads the 3D view under reduced motion until the person picks it', async () => {
    reduceMotion();
    const user = userEvent.setup();
    setup(1280);
    expect(await screen.findByTestId('flat-view')).toBeInTheDocument();
    expect(screen.queryByTestId('3d-view')).toBeNull();
    await user.click(screen.getByRole('button', { name: '3D view' }));
    const three = await screen.findByTestId('3d-view');
    expect(three).toHaveAttribute('data-active', 'true');
    await user.click(screen.getByRole('button', { name: 'Flat view' }));
    expect(three).toHaveAttribute('data-active', 'false');
  });
});

describe('Graph tab search and facts', () => {
  it('shows the facts of the picked node with their sources', async () => {
    const user = userEvent.setup();
    setup(1280);
    await pickApple(user);
    const facts = factsOf(kg, apple.id);
    expect(facts.length).toBeGreaterThan(0);
    const panel = await screen.findByRole('region', { name: /facts/i });
    await waitFor(() => expect(within(panel).getAllByRole('listitem')).toHaveLength(facts.length));
    expect(within(panel).getAllByText(facts[0]!.source_ref, { exact: false }).length).toBeGreaterThan(0);
  });

  it('words the fact count of a node with one fact in the singular, and of a node with more in the plural', () => {
    const one = kg.nodes.find((n) => factsOf(kg, n.id).length === 1)!;
    const view = renderInApp(<FactsPanel kg={kg} node={one} />);
    expect(screen.getByRole('status')).toHaveTextContent(/^1 fact mentions this node$/);
    view.unmount();
    renderInApp(<FactsPanel kg={kg} node={apple} />);
    expect(screen.getByRole('status')).toHaveTextContent(`${fmt.int(factsOf(kg, apple.id).length)} facts mention this node`);
  });

  it('gives every form field of the toolbar an id or a name', async () => {
    setup(1280);
    await screen.findByRole('combobox', { name: /Company/ });
    const fields = [...document.querySelectorAll('input, select, textarea')];
    expect(fields.length).toBeGreaterThan(0);
    for (const f of fields) expect(f.id || f.getAttribute('name'), f.outerHTML.slice(0, 60)).toBeTruthy();
  });

  it('hands the agent a question about a company that the knowledge graph answers', async () => {
    const user = userEvent.setup();
    const app = setup(1280);
    await pickApple(user);
    await user.click(await screen.findByRole('button', { name: 'Ask the agent' }));
    expect(app.askAgent).toHaveBeenCalledWith('Which companies share a vendor with Apple Inc.?');
  });

  it('asks which companies buy from a vendor, and which operate in a sector', async () => {
    const user = userEvent.setup();
    const vendor = kg.nodes.find((n) => n.type === 'vendor')!;
    const sector = kg.nodes.find((n) => n.type === 'sector')!;
    const view = renderInApp(<FactsPanel kg={kg} node={vendor} />);
    await user.click(screen.getByRole('button', { name: 'Ask the agent' }));
    expect(view.state.askAgent).toHaveBeenCalledWith(`Which companies buy from ${vendor.label}?`);
    view.unmount();
    const next = renderInApp(<FactsPanel kg={kg} node={sector} />);
    await user.click(screen.getByRole('button', { name: 'Ask the agent' }));
    expect(next.state.askAgent).toHaveBeenCalledWith(`Which companies operate in ${sector.label}?`);
  });

  it("opens the company's drawer from a company node, from the button that opened it", async () => {
    const user = userEvent.setup();
    const { state } = renderInApp(<FactsPanel kg={kg} node={apple} />);
    const button = screen.getByRole('button', { name: 'Open company' });
    await user.click(button);
    expect(state.openCompany).toHaveBeenCalledWith('AAPL', button);
  });
});

describe('Graph tab show all', () => {
  it('toggles the button and notes the cap', async () => {
    const user = userEvent.setup();
    setup(1280);
    const btn = await screen.findByRole('button', { name: 'Show all 6,447 facts' });
    expect(btn).toHaveAttribute('aria-pressed', 'false');
    await user.click(btn);
    expect(btn).toHaveAttribute('aria-pressed', 'true');
    expect(await screen.findByText(/Showing the 800 most connected of 1,866 nodes/)).toBeInTheDocument();
  });
});

describe('Graph tab drawing title', () => {
  const focus = kg.nodes.find((n) => n.id === FOCUS)!;
  const drawn = buildGraph(kg, { focus: FOCUS, sector: null, relations: DEFAULT_RELATIONS, showAll: false }, null);
  const title = (name: string | RegExp) => screen.findByRole('heading', { level: 3, name });

  it('names the company the drawing is around, and no one company under Show all', async () => {
    const user = userEvent.setup();
    setup(1280);
    expect(await title(`Facts around ${focus.label}`)).toBeInTheDocument();
    await user.click(await screen.findByRole('button', { name: 'Show all 6,447 facts' }));
    expect(await title('Facts across the graph')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { level: 3, name: /^Facts around/ })).toBeNull();
  });

  it('keeps naming the centre of the drawing when a node in it is selected', async () => {
    const user = userEvent.setup();
    const near = drawn.nodes.find((n) => n.type === 'vendor' && kg.nodes.filter((m) => m.label === n.label).length === 1)!;
    setup(1280);
    await user.type(await screen.findByRole('textbox', { name: 'Find a node' }), near.label);
    await user.click(within(await screen.findByRole('list', { name: 'Matching nodes' })).getByRole('button', { name: near.label }));
    expect(await screen.findByRole('heading', { level: 4, name: near.label })).toBeInTheDocument();
    expect(await title(`Facts around ${focus.label}`)).toBeInTheDocument();
  });

  it('names the new centre when the company chosen moves the drawing', async () => {
    const user = userEvent.setup();
    expect(apple.id).not.toBe(FOCUS);
    setup(1280);
    expect(await title(`Facts around ${focus.label}`)).toBeInTheDocument();
    await user.selectOptions(await screen.findByRole('combobox', { name: /Company/ }), apple.id);
    expect(await title('Facts around Apple Inc.')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { level: 3, name: `Facts around ${focus.label}` })).toBeNull();
  });
});

describe('Graph tab provenance', () => {
  it('marks the recorded graph as read from the committed snapshot, not a database query', async () => {
    setup(1280);
    await screen.findByTestId('3d-view');
    const source = 'frontend/web/src/data/snapshot.json (kg), exported from the knowledge-graph triples';
    expect(screen.getAllByText(`Source: ${source}`, { exact: false }).length).toBeGreaterThan(0);
    expect(screen.getAllByRole('button', { name: `Read from a committed results file: ${source}` }).length).toBeGreaterThan(0);
    expect(screen.queryByRole('button', { name: /Summed by a read-only database query/ })).toBeNull();
  });
});
