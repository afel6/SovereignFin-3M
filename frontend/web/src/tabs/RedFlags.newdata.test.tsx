import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { AppState } from '@/app/context';
import { monthsBetween } from '@/lib/format';
import { SNAPSHOT } from '@/lib/source';
import type { Exhibit, ExhibitRow, FlagRow, Panel, ReasonRow, RedflagsShape, WindowRow, WindowsPanel } from '@/lib/types';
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

function windows(train: number, validation: number, test: number): WindowsPanel {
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

describe('Red flags tab with other red-flags data', () => {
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

  it('words a case of one flagged invoice in the singular: title and chart label', async () => {
    const rows = [exhibitRow(FLAGGED_DATES[0], 0, true), ...OTHER_DATES.map((d, i) => exhibitRow(d, 5 + i, false))];
    renderWith({ exhibit: { ...exhibit, rows } });
    expect(await screen.findByRole('heading', { name: '1 invoice in 1 day, just under the $10,000 approval limit' })).toBeInTheDocument();
    expect(screen.getByRole('img', {
      name: '3 invoices from one vendor; 1 is flagged and sits just under the $10,000.00 approval limit.',
    })).toBeInTheDocument();
  });

  it('words the chart label of several flagged invoices in the plural', async () => {
    renderWith({ exhibit });
    await screen.findByRole('heading', { name: /approval limit/ });
    expect(screen.getByRole('img', {
      name: '7 invoices from one vendor; 5 are flagged and sit just under the $10,000.00 approval limit.',
    })).toBeInTheDocument();
  });

  const tag = () => document.querySelector('.exhibit .ex-head .tag')?.textContent ?? null;

  it.each([
    ['2023-10-02', 'Held-out test window'],
    ['2023-06-30', 'Validation window'],
    ['2023-03-31', 'Training window'],
  ])('tags the case by the window its anchor was paid in (%s: %s)', async (paid, expected) => {
    const rows = exhibit.rows.map((r) => (r.txn_id === exhibit.anchor_txn_id ? { ...r, paid_on: paid } : r));
    renderWith({ exhibit: { ...exhibit, rows }, windows: windows(1800, 300, 412) });
    await screen.findByRole('heading', { name: /approval limit/ });
    expect(tag()).toBe(expected);
  });

  it('tags an unpaid anchor by its invoice date', async () => {
    const rows = exhibit.rows.map((r) => (r.txn_id === exhibit.anchor_txn_id ? { ...r, paid_on: null, invoice_date: '2023-05-02' } : r));
    renderWith({ exhibit: { ...exhibit, rows }, windows: windows(1800, 300, 412) });
    await screen.findByRole('heading', { name: /approval limit/ });
    expect(tag()).toBe('Validation window');
  });

  it('draws no window tag when the snapshot has no windows', async () => {
    renderWith({ exhibit, windows: undefined });
    await screen.findByRole('heading', { name: /approval limit/ });
    expect(document.querySelector('.exhibit .ex-head .ex-tag')?.textContent).toBe('Exhibit A');
    expect(tag()).toBeNull();
  });

  it('shows the note when the exhibit is null', async () => {
    renderWith({ exhibit: null, exhibit_note: 'No split case in the test window.' });
    expect(await screen.findByText('No split case in the test window.')).toBeInTheDocument();
    expect(document.querySelectorAll('.b-risk')).toHaveLength(0);
  });

  it('lists the 25 rows of a reason kind with its own count line', async () => {
    renderWith({ top_by_kind: { split_payment: splitFlags(25) } });
    const chips = await screen.findAllByRole('button', { name: /Split just under the approval limit/ });
    await userEvent.click(chips[0]);
    expect(await screen.findByText('Showing 25 of 444 flagged invoices of this kind, highest score first')).toBeInTheDocument();
    const shown = new Set(screen.getAllByText(/^SPLIT-\d+$/).map((n) => n.textContent));
    expect(shown.size).toBe(25);
  });

  it('states the flagged count of every window from the windows fixture', async () => {
    renderWith({ windows: windows(1800, 300, 412) });
    expect(await screen.findByText(
      'Of 2,512 flags, 1,800 (72%) are in the training window, 300 in validation and 412 in the held-out test window.',
    )).toBeInTheDocument();
    expect(screen.queryByTestId('windows-note')).toBeNull();
  });

  it('words a first window of one flag in the singular', async () => {
    renderWith({ windows: windows(1, 300, 412) });
    expect(await screen.findByText(
      'Of 713 flags, 1 (0%) is in the training window, 300 in validation and 412 in the held-out test window.',
    )).toBeInTheDocument();
  });

  it('words one flag in no window, with no window rows, in the singular', async () => {
    renderWith({ windows: { ...panel<WindowRow>([]), outside: { invoices: 9, flagged: 1 } } });
    expect(await screen.findByText('Of 1 flag, 1 is in no window.')).toBeInTheDocument();
  });

  it('counts flags outside every window in the total and shows the panel note when present', async () => {
    const note = 'Some scored invoices fall in no model window: their event date is after the test window.';
    renderWith({ windows: { ...windows(1700, 300, 400), outside: { invoices: 900, flagged: 100 }, note } });
    expect(await screen.findByText(
      'Of 2,500 flags, 1,700 (68%) are in the training window, 300 in validation, 400 in the held-out test window and 100 in no window.',
    )).toBeInTheDocument();
    expect(screen.getByTestId('windows-note')).toHaveTextContent(note);
  });

  it('falls back without month_basis and windows: invoice-month title, no band, caveat from the results file', async () => {
    renderWith({ heatmap: { ...BASE.heatmap, month_basis: undefined }, windows: undefined });
    await screen.findByRole('table', { name: /per company and invoice month/i });
    expect(screen.getByRole('heading', { name: /invoice month/ })).toBeInTheDocument();
    expect(screen.queryByText(/Training window/)).not.toBeInTheDocument();
    expect(screen.getByText(/only the test window.s scores are held out/)).toBeInTheDocument();
  });

  it('says the snapshot has no exhibit when both exhibit and exhibit_note are missing', async () => {
    renderWith({ exhibit: undefined, exhibit_note: undefined });
    expect(await screen.findByText('This snapshot has no exhibit case to draw.')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Open the company with the most flags' })).toBeInTheDocument();
  });
});

describe('Red flags headline', () => {
  const flagged = SNAPSHOT.summary.totals.rows[0].flagged_count;
  const reasons = (noReason: number): Panel<ReasonRow> => panel<ReasonRow>([
    { reason_kind: 'weekend_payment', invoice_count: flagged - noReason, flagged_amount: 1 },
    { reason_kind: null, invoice_count: noReason, flagged_amount: 1 },
  ]);

  const lead = async (): Promise<string> => (await screen.findByText(/^Out of /)).textContent ?? '';

  it('says how many flags name their rule, in the singular for one', async () => {
    renderWith({ reasons: reasons(flagged - 1) });
    expect(await lead()).toMatch(/\. 1 of the flags names the rule the invoice or its payment broke,/);
  });

  it('says how many flags name their rule, in the plural for two', async () => {
    renderWith({ reasons: reasons(flagged - 2) });
    expect(await lead()).toMatch(/\. 2 of the flags name the rule the invoice or its payment broke,/);
  });
});

describe('Red flags heatmap months', () => {
  it('widens the months to an event month after the last invoice month, so no flagged cell is dropped', async () => {
    const totals = SNAPSHOT.summary.totals.rows[0];
    const byTicker = new Map<string, number>();
    for (const r of BASE.heatmap.rows) byTicker.set(r.ticker, (byTicker.get(r.ticker) ?? 0) + r.flagged_count);
    const ticker = [...byTicker.entries()].sort((a, b) => b[1] - a[1])[0][0];
    const late = { ticker, month: '2024-02-01', flagged_count: 3, flagged_amount: 100 };
    renderWith({ heatmap: { ...BASE.heatmap, rows: [...BASE.heatmap.rows, late] } });
    const table = await screen.findByRole('table', { name: /per company and event month/i });
    const row = within(table).getByRole('rowheader', { name: ticker }).closest('tr')!;
    expect(row.querySelectorAll('td.c')).toHaveLength(monthsBetween(totals.first_invoice_date, '2024-02').length);
    const cells = row.querySelectorAll('td.c');
    expect(cells[cells.length - 1]).toHaveTextContent('3');
  });
});
