import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/webgl', () => ({ hasWebGL: () => true }));
vi.mock('@/tabs/graph/Graph3D', () => ({
  default: (p: { active: boolean }) => <div data-testid="3d-view" data-active={String(p.active)} />,
}));
vi.mock('@/tabs/graph/GraphFlat', () => ({ GraphFlat: () => <div data-testid="flat-view" /> }));

import { NOTE, factsOf } from '@/lib/graph';
import { SNAPSHOT } from '@/lib/source';
import Graph from '@/tabs/Graph';
import { renderInApp } from '@/test/renderInApp';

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

beforeEach(() => { window.innerWidth = 1280; });
afterEach(() => { window.innerWidth = realWidth; });

describe('Graph tab views', () => {
  it('shows the flat view with the narrow note on a phone width', async () => {
    setup(400);
    expect(await screen.findByTestId('flat-view')).toBeInTheDocument();
    expect(screen.getByText(NOTE.narrow)).toBeInTheDocument();
    expect(screen.queryByTestId('3d-view')).toBeNull();
  });

  it('loads the 3D view on a wide screen and crossfades to flat on request, the 3D view kept but hidden and paused', async () => {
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
    await waitFor(() => expect(three).toHaveAttribute('data-active', 'false'));
  });

  it('resumes the kept 3D view before it fades back in', async () => {
    const user = userEvent.setup();
    setup(1280);
    const three = await screen.findByTestId('3d-view');
    await user.click(screen.getByRole('button', { name: 'Flat view' }));
    await waitFor(() => expect(three).toHaveAttribute('data-active', 'false'));
    await user.click(screen.getByRole('button', { name: '3D view' }));
    expect(three).toHaveAttribute('data-active', 'true');
    expect(three.closest('[data-view]')).not.toHaveAttribute('inert');
    expect(screen.getByTestId('flat-view').closest('[data-view]')).toHaveAttribute('inert');
  });

  it('never loads the 3D view under reduced motion until the person picks it', async () => {
    vi.stubGlobal('matchMedia', (q: string) => ({
      matches: q === '(prefers-reduced-motion: reduce)', media: q,
      addEventListener: () => undefined, removeEventListener: () => undefined,
    }));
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

  it('hands the question about late vendors to the agent', async () => {
    const user = userEvent.setup();
    const app = setup(1280);
    await pickApple(user);
    await user.click(await screen.findByRole('button', { name: 'Ask the agent' }));
    expect(app.askAgent).toHaveBeenCalledWith('Which vendors does Apple Inc. pay late?');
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
