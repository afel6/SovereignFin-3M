import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AppState } from '@/app/context';
import { fmt, monthsBetween } from '@/lib/format';
import { EntranceScope, forgetEntrances } from '@/lib/motion';
import { reasonLabel } from '@/lib/reasons';
import { SNAPSHOT } from '@/lib/source';
import RedFlags from '@/tabs/RedFlags';
import { renderInApp } from '@/test/renderInApp';

vi.mock('@/components/EChart', () => ({
  EChart: (p: { ariaLabel: string }) => <div role="img" aria-label={p.ariaLabel} />,
}));

// Every expected value below is read from the committed snapshot (d5fc65a), never typed in.
const TOTALS = SNAPSHOT.summary.totals.rows[0];
const RED = SNAPSHOT.redflags;
const EXHIBIT = RED.exhibit!;
const WINDOWS = RED.windows!;
const MONTHS = monthsBetween(TOTALS.first_invoice_date, TOTALS.last_invoice_date);
const SHOWN_COMPANIES = 20;
const TABLE_ROWS = RED.top_flags.rows.length;
const MS_PER_DAY = 86_400_000;

function renderTab(): AppState {
  return renderInApp(<RedFlags />).state;
}

const heatmap = () => screen.findByRole('table', { name: /per company and event month/i });

/** Months of `months` inside a window (null bounds are open). */
function monthsIn(w: { start: string | null; end: string | null }): number {
  return MONTHS.filter((m) => (w.start === null || m >= w.start.slice(0, 7)) && (w.end === null || m <= w.end.slice(0, 7))).length;
}

describe('Red flags tab with the committed snapshot', () => {
  it('holds the data this tab is drawn from (the snapshot carries every red-flags field)', () => {
    expect(RED.heatmap.month_basis).toBe('event');
    expect(EXHIBIT).not.toBeNull();
    expect(WINDOWS.rows.map((w) => w.window)).toEqual(['train', 'validation', 'test']);
    expect(Object.keys(RED.top_by_kind ?? {}).sort()).toEqual(
      ['amount_spike', 'duplicate_invoice', 'new_vendor_large', 'split_payment', 'weekend_payment'],
    );
  });

  it('says the flagged count in the h1', async () => {
    renderTab();
    const h1 = await screen.findByRole('heading', { level: 1 });
    expect(h1).toHaveAccessibleName(`${fmt.int(TOTALS.flagged_count)} invoices flagged as possible fraud`);
  });

  it('labels the heatmap by event month: 20 company rows with a cell per month, and all companies on request', async () => {
    renderTab();
    const table = await heatmap();
    expect(screen.getByRole('heading', { name: 'Flagged invoices by company and event month' })).toBeInTheDocument();
    const rows = within(table).getAllByRole('rowheader');
    expect(rows).toHaveLength(SHOWN_COMPANIES);
    for (const th of rows) expect(th.closest('tr')!.querySelectorAll('td.c')).toHaveLength(MONTHS.length);
    await userEvent.click(screen.getByRole('button', { name: `Show all ${TOTALS.company_count} companies` }));
    expect(within(table).getAllByRole('rowheader')).toHaveLength(TOTALS.company_count);
  });

  it('draws the train, validation and test bands over the months each window covers', async () => {
    renderTab();
    const table = await heatmap();
    const band = within(table).getAllByRole('columnheader').filter((th) => th.getAttribute('scope') === 'colgroup');
    expect(band.map((th) => th.textContent)).toEqual(['Training window, in-sample', 'Validation', 'Held-out test']);
    expect(band.map((th) => Number(th.getAttribute('colspan')))).toEqual(WINDOWS.rows.map(monthsIn));
  });

  it('states the in-sample caveat with the flagged count of every window', async () => {
    renderTab();
    const [train, validation, test] = WINDOWS.rows;
    const total = train.flagged + validation.flagged + test.flagged;
    const share = fmt.pct(train.flagged / total, 0);
    expect(await screen.findByText(
      `Of ${fmt.int(total)} flags, ${fmt.int(train.flagged)} (${share}) are in the training window, `
      + `${fmt.int(validation.flagged)} in validation and ${fmt.int(test.flagged)} in the held-out test window.`,
    )).toBeInTheDocument();
  });

  it('draws Exhibit A from the snapshot: title, rule, limit line, flagged and unflagged bars', async () => {
    const state = renderTab();
    const flagged = EXHIBIT.rows.filter((r) => r.flagged);
    const dates = flagged.map((r) => Date.parse(`${r.invoice_date}T00:00:00Z`));
    const days = Math.round((Math.max(...dates) - Math.min(...dates)) / MS_PER_DAY) + 1;
    const limit = fmt.int(EXHIBIT.threshold!);
    expect(await screen.findByRole('heading', {
      name: `${flagged.length} invoices in ${days} days, each just under the $${limit} approval limit`,
    })).toBeInTheDocument();
    expect(screen.getByText(EXHIBIT.rule)).toBeInTheDocument();
    expect(screen.getByText(`$${limit} approval limit`)).toBeInTheDocument();
    expect(document.querySelectorAll('.exhibit .b-risk')).toHaveLength(flagged.length);
    expect(document.querySelectorAll('.exhibit .b-off')).toHaveLength(EXHIBIT.rows.length - flagged.length);
    expect(screen.getAllByText('not flagged')).toHaveLength(EXHIBIT.rows.length - flagged.length);
    for (const r of EXHIBIT.rows) expect(screen.getByText(r.invoice_number)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: EXHIBIT.company.name }));
    expect(vi.mocked(state.openCompany).mock.calls[0][0]).toBe(EXHIBIT.company.ticker);
  });

  it('lists a reason kind from top_by_kind with its own "showing 25 of N" line', async () => {
    renderTab();
    const panel = RED.top_by_kind!.split_payment!;
    const chips = await screen.findAllByRole('button', { name: reasonLabel('split_payment') });
    await userEvent.click(chips[chips.length - 1]);
    expect(await screen.findByText(
      `Showing ${panel.rows.length} of ${fmt.int(panel.rows[0].total_rows)} flagged invoices of this kind`,
    )).toBeInTheDocument();
    for (const r of panel.rows) expect(screen.getAllByText(r.invoice_number).length).toBeGreaterThan(0);
  });

  it('counts the table rows and prints scores with four decimals, never 1.0000', async () => {
    renderTab();
    expect(await screen.findByText(
      `Showing ${TABLE_ROWS} of ${fmt.int(RED.top_flags.rows[0].total_rows)} flagged invoices, highest score first`,
    )).toBeInTheDocument();
    const scores = screen.getAllByText(/^\d\.\d{4}$/);
    expect(scores.length).toBeGreaterThan(0);
    expect(scores.map((n) => n.textContent)).not.toContain('1.0000');
  });

  it('opens the company of a clicked ticker', async () => {
    const state = renderTab();
    const ticker = RED.top_flags.rows[0].ticker;
    await heatmap();
    const buttons = screen.getAllByRole('button', { name: ticker });
    await userEvent.click(buttons[buttons.length - 1]);
    expect(state.openCompany).toHaveBeenCalledTimes(1);
    expect(vi.mocked(state.openCompany).mock.calls[0][0]).toBe(ticker);
  });
});

describe('Red flags entrances, once per tab per session', () => {
  afterEach(() => { forgetEntrances(); vi.unstubAllGlobals(); });

  const mountTab = () => renderInApp(<EntranceScope name="flags"><RedFlags /></EntranceScope>);
  const reasonBars = () => [...document.querySelectorAll<HTMLElement>('.bars .bar span')];
  const firstRows = () => [...document.querySelectorAll<HTMLElement>('table.flags tbody tr')].slice(0, 3);

  it('cascades the heatmap, grows the reason bars and fades the first table rows on the first visit only', async () => {
    const first = mountTab();
    await heatmap();
    expect(document.querySelector('.heat-veil')).not.toBeNull();
    expect(reasonBars().length).toBe(RED.reasons.rows.length);
    for (const bar of reasonBars()) expect(bar.style.transform).toContain('scaleX(0)');
    for (const row of firstRows()) expect(row.style.opacity).toBe('0');
    expect(document.querySelectorAll('.exhibit rect[style*="scaleY(0)"]')).toHaveLength(EXHIBIT.rows.length);
    first.unmount();

    mountTab();
    await heatmap();
    expect(document.querySelector('.heat-veil')).toBeNull();
    for (const bar of reasonBars()) expect(bar.style.transform).not.toContain('scaleX(0)');
    for (const row of firstRows()) expect(row.style.opacity).not.toBe('0');
    expect(document.querySelectorAll('.exhibit rect[style*="scaleY(0)"]')).toHaveLength(0);
  });

  it('shows the final state at once under reduced motion', async () => {
    vi.stubGlobal('matchMedia', (q: string) => ({
      matches: q === '(prefers-reduced-motion: reduce)', media: q,
      addEventListener: () => undefined, removeEventListener: () => undefined,
    }));
    mountTab();
    await heatmap();
    expect(document.querySelector('.heat-veil')).toBeNull();
    for (const bar of reasonBars()) expect(bar.style.transform).not.toContain('scaleX(0)');
    for (const row of firstRows()) expect(row.style.opacity).not.toBe('0');
    expect(document.querySelectorAll('.exhibit rect[style*="scaleY(0)"]')).toHaveLength(0);
  });
});
