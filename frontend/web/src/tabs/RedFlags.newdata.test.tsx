import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AppState } from '@/app/context';
import { SNAPSHOT } from '@/lib/source';
import type { Exhibit, ExhibitRow, FlagRow, Panel, RedflagsShape, WindowRow } from '@/lib/types';
import RedFlags from '@/tabs/RedFlags';
import { renderInApp } from '@/test/renderInApp';

const held = vi.hoisted(() => ({ redflags: null as unknown }));

vi.mock('@/components/EChart', () => ({
  EChart: (p: { ariaLabel: string }) => <div role="img" aria-label={p.ariaLabel} />,
}));

vi.mock('@/app/useShape', async () => {
  const { SNAPSHOT: snap } = await import('@/lib/source');
  const { companyNames } = await import('@/lib/companies');
  const names = companyNames(snap.kg);
  const cache = new Map<string, { data: unknown; origin: 'recorded'; error: null }>();
  const sourced = (name: string) => {
    const data = name === 'redflags' ? held.redflags : (snap as unknown as Record<string, unknown>)[name];
    const hit = cache.get(name);
    if (hit && hit.data === data) return hit;
    const next = { data, origin: 'recorded' as const, error: null };
    cache.set(name, next);
    return next;
  };
  return { useShape: (name: string) => sourced(name), useCompanyNames: () => names };
});

const BASE = SNAPSHOT.redflags;
const EXHIBIT_TICKER = 'KO';
const EXHIBIT_NAME = 'Coca-Cola Company';
const LIMIT = 10_000;
const RULE = 'Highest-scoring split flag in the test window';
const MS_PER_DAY = 86_400_000;

function renderWith(patch: Partial<RedflagsShape>): AppState {
  held.redflags = { ...BASE, ...patch };
  return renderInApp(<RedFlags />).state;
}

function panel<R>(rows: R[]): Panel<R> {
  return { query: 'fixture', params: {}, rows };
}

function windows(train: number, validation: number, test: number): Panel<WindowRow> {
  return panel<WindowRow>([
    { window: 'train', start: '2022-01', end: '2023-03', invoices: 100_000, flagged: train },
    { window: 'validation', start: '2023-04', end: '2023-08', invoices: 20_000, flagged: validation },
    { window: 'test', start: '2023-09', end: '2023-12', invoices: 29_000, flagged: test },
  ]);
}

const FLAGGED_DATES = ['2023-10-02', '2023-10-05', '2023-10-09', '2023-10-12', '2023-10-16'];
const OTHER_DATES = ['2023-10-03', '2023-10-14'];

function exhibitRow(date: string, i: number, flagged: boolean): ExhibitRow {
  return {
    txn_id: 9000 + i, invoice_number: `EX-${i}`, invoice_date: date, paid_on: date,
    amount: flagged ? 9500 + i * 10 : 4200 + i, score: flagged ? 0.9 : null, flagged,
    reason_kinds: flagged ? ['split_payment'] : [],
  };
}

const exhibit: Exhibit = {
  rule: RULE, anchor_txn_id: 9000, company: { ticker: EXHIBIT_TICKER, name: EXHIBIT_NAME },
  vendor: { vendor_id: 7, vendor_name: 'Fixture Supplies' }, window_days: 30, threshold: LIMIT, source: 'fixture query',
  rows: [
    ...FLAGGED_DATES.map((d, i) => exhibitRow(d, i, true)),
    ...OTHER_DATES.map((d, i) => exhibitRow(d, 5 + i, false)),
  ],
};

function splitFlags(n: number): Panel<FlagRow> {
  return panel(Array.from({ length: n }, (_, i): FlagRow => ({
    ...BASE.top_flags.rows[0], txn_id: 50_000 + i, invoice_number: `SPLIT-${i}`, vendor_name: `Split vendor ${i}`,
    reasons: ['Split just under the approval limit'], reason_kinds: ['split_payment'], total_rows: 444,
  })));
}

beforeEach(() => { held.redflags = null; });

describe('Red flags tab with newer snapshot data', () => {
  it('titles the heatmap by event month and names the three windows in its band', async () => {
    renderWith({ heatmap: { ...BASE.heatmap, month_basis: 'event' }, windows: windows(1800, 300, 412) });
    const table = await screen.findByRole('table', { name: /per company and event month/i });
    expect(screen.getByRole('heading', { name: /event month/ })).toBeInTheDocument();
    expect(within(table).getByText(/Training window/)).toBeInTheDocument();
    expect(within(table).getByText(/Validation/)).toBeInTheDocument();
    expect(within(table).getByText(/Held-out test/)).toBeInTheDocument();
  });

  it('draws the band when the training window has an open start (start null, as the live route sends it)', async () => {
    const open = windows(1776, 317, 419);
    const rows = open.rows.map((w) => (w.window === 'train' ? { ...w, start: null } : w));
    renderWith({ heatmap: { ...BASE.heatmap, month_basis: 'event' }, windows: { ...open, rows } });
    const table = await screen.findByRole('table', { name: /per company and event month/i });
    expect(within(table).getByText(/Training window/)).toBeInTheDocument();
    expect(within(table).getByText(/Held-out test/)).toBeInTheDocument();
    expect(screen.queryByText(/could not be drawn/)).not.toBeInTheDocument();
  });

  it('draws Exhibit A from the fixture: title, bars, labels, rule and company button', async () => {
    const state = renderWith({ exhibit });
    const dayMs = FLAGGED_DATES.map((d) => Date.parse(`${d}T00:00:00Z`));
    const days = Math.round((Math.max(...dayMs) - Math.min(...dayMs)) / MS_PER_DAY) + 1;
    expect(await screen.findByRole('heading', {
      name: `5 invoices in ${days} days, each just under the $10,000 approval limit`,
    })).toBeInTheDocument();
    expect(document.querySelectorAll('.b-risk')).toHaveLength(FLAGGED_DATES.length);
    expect(screen.getAllByText('not flagged')).toHaveLength(OTHER_DATES.length);
    expect(screen.getByText(RULE)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: EXHIBIT_NAME }));
    expect(vi.mocked(state.openCompany).mock.calls[0][0]).toBe(EXHIBIT_TICKER);
  });

  it('shows the note when the exhibit is null', async () => {
    renderWith({ exhibit: null, exhibit_note: 'No split case in the test window.' });
    expect(await screen.findByText('No split case in the test window.')).toBeInTheDocument();
    expect(document.querySelectorAll('.b-risk')).toHaveLength(0);
  });

  it('lists the 25 rows of a reason kind with its own count line', async () => {
    renderWith({ top_by_kind: { split_payment: splitFlags(25) } });
    await screen.findByRole('table', { name: /per company and invoice month/i });
    const chips = screen.getAllByRole('button', { name: /Split just under the approval limit/ });
    await userEvent.click(chips[0]);
    expect(await screen.findByText('Showing 25 of 444 flagged invoices of this kind')).toBeInTheDocument();
    const shown = new Set(screen.getAllByText(/^SPLIT-\d+$/).map((n) => n.textContent));
    expect(shown.size).toBe(25);
  });

  it('states the training-window share from the windows fixture', async () => {
    renderWith({ windows: windows(1800, 300, 412) });
    expect(await screen.findByText(
      '1,800 of 2,512 flags (72%) fall in the training window; 412 are in the held-out test window.',
    )).toBeInTheDocument();
  });
});
