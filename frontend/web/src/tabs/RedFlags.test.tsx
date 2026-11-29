import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { AppState } from '@/app/context';
import { fmt, monthsBetween } from '@/lib/format';
import { EntranceScope } from '@/lib/motion';
import { reasonLabel } from '@/lib/reasons';
import { SNAPSHOT } from '@/lib/source';
import RedFlags from '@/tabs/RedFlags';
import { holdMotionClock } from '@/test/motionClock';
import { renderInApp } from '@/test/renderInApp';
import { reduceMotion } from '@/test/reducedMotion';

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

  it('tags Exhibit A with the window its anchor was paid in, read from the snapshot windows', async () => {
    renderTab();
    const anchor = EXHIBIT.rows.find((r) => r.txn_id === EXHIBIT.anchor_txn_id)!;
    const test = WINDOWS.rows.find((w) => w.window === 'test')!;
    const paid = anchor.paid_on ?? anchor.invoice_date;
    expect(paid >= test.start! && paid <= test.end!).toBe(true);
    await screen.findByRole('heading', { name: /approval limit/ });
    expect(document.querySelector('.exhibit .ex-head .tag')?.textContent).toBe('Held-out test window');
  });

  it('rings the flagged bars of Exhibit A and never an unflagged bar between them', async () => {
    renderTab();
    await screen.findByText(EXHIBIT.rule);
    const span = (r: Element): [number, number] => [Number(r.getAttribute('x')), Number(r.getAttribute('x')) + Number(r.getAttribute('width'))];
    const rings = [...document.querySelectorAll('.exhibit svg path')].map((p) => {
      const d = /^M([\d.]+) [\d.-]+ H([\d.]+)/.exec(p.getAttribute('d') ?? '');
      if (!d) throw new Error(`not a ring path: ${p.getAttribute('d')}`);
      return [Number(d[1]), Number(d[2])] as const;
    });
    expect(rings.length).toBeGreaterThan(0);
    const inRing = ([a, b]: [number, number]) => rings.some(([l, r]) => a >= l && b <= r);
    const touchesRing = ([a, b]: [number, number]) => rings.some(([l, r]) => b > l && a < r);
    for (const bar of document.querySelectorAll('.exhibit rect.b-risk')) expect(inRing(span(bar))).toBe(true);
    const off = [...document.querySelectorAll('.exhibit rect.b-off')];
    expect(off.length).toBe(EXHIBIT.rows.filter((r) => !r.flagged).length);
    for (const bar of off) expect(touchesRing(span(bar))).toBe(false);
  });

  it('counts the flags without a rule reason against all such flags when no panel lists them', async () => {
    renderTab();
    const kindTotal = RED.reasons.rows.find((r) => r.reason_kind === null)!.invoice_count;
    const listed = RED.top_flags.rows.filter((r) => r.reason_kinds.length === 0).length;
    const chips = await screen.findAllByRole('button', { name: reasonLabel(null) });
    await userEvent.click(chips[chips.length - 1]);
    expect(await screen.findByText(
      `${listed} of the ${RED.top_flags.rows.length} listed flags are of this kind, out of ${fmt.int(kindTotal)} flagged invoices of this kind in all, highest score first`,
    )).toBeInTheDocument();
  });

  it('lists a reason kind from top_by_kind with its own "showing 25 of N" line', async () => {
    renderTab();
    const panel = RED.top_by_kind!.split_payment!;
    const chips = await screen.findAllByRole('button', { name: reasonLabel('split_payment') });
    await userEvent.click(chips[chips.length - 1]);
    expect(await screen.findByText(
      `Showing ${panel.rows.length} of ${fmt.int(panel.rows[0].total_rows)} flagged invoices of this kind, highest score first`,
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

  it("counts the rows of a chosen company against that company's flags, and names the chosen sort", async () => {
    renderTab();
    const ticker = RED.top_flags.rows[0].ticker;
    const shown = RED.top_flags.rows.filter((r) => r.ticker === ticker).length;
    const total = RED.heatmap.rows.filter((r) => r.ticker === ticker).reduce((n, r) => n + r.flagged_count, 0);
    await userEvent.selectOptions(await screen.findByLabelText('Company'), ticker);
    expect(await screen.findByText(`Showing ${shown} of ${fmt.int(total)} flagged invoices of ${ticker}, highest score first`)).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText('Sort by'), 'amount:-1');
    expect(await screen.findByText(`Showing ${shown} of ${fmt.int(total)} flagged invoices of ${ticker}, highest amount first`)).toBeInTheDocument();
  });

  it('says the tied scores are ordered by transaction id only while the rows are sorted by score', async () => {
    expect(new Set(RED.top_flags.rows.map((r) => r.score)).size).toBe(1);
    renderTab();
    const tie = `All ${TABLE_ROWS} listed flags tie at score ${fmt.score(RED.top_flags.rows[0].score)}; ties are ordered by transaction id.`;
    expect(await screen.findByText(tie)).toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText('Sort by'), 'amount:-1');
    expect((await screen.findAllByText(/, highest amount first$/)).length).toBeGreaterThan(0);
    expect(screen.queryByText(/ties are ordered/)).toBeNull();
    await userEvent.selectOptions(screen.getByLabelText('Sort by'), 'score:1');
    expect(await screen.findByText(tie)).toBeInTheDocument();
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
  // Entrances are remembered for the page session (this test file): each test mounts a tab name of its own.
  const mountTab = (name: string) => renderInApp(<EntranceScope name={name}><RedFlags /></EntranceScope>);
  const reasonBars = () => [...document.querySelectorAll<HTMLElement>('.bars .bar span')];
  const firstRows = () => [...document.querySelectorAll<HTMLElement>('table.flags tbody tr')].slice(0, 3);

  it('cascades the heatmap, grows the reason bars and fades the first table rows on the first visit only', async () => {
    // Held still, every entrance stands at its start, however fast the machine runs.
    holdMotionClock();
    const first = mountTab('flags-visits');
    await heatmap();
    expect(document.querySelector('.heat-veil')).not.toBeNull();
    expect(reasonBars().length).toBe(RED.reasons.rows.length);
    for (const bar of reasonBars()) expect(bar.style.transform).toContain('scaleX(0)');
    for (const row of firstRows()) expect(row.style.opacity).toBe('0');
    expect(document.querySelectorAll('.exhibit rect[style*="scaleY(0)"]')).toHaveLength(EXHIBIT.rows.length);
    first.unmount();

    mountTab('flags-visits');
    await heatmap();
    expect(document.querySelector('.heat-veil')).toBeNull();
    for (const bar of reasonBars()) expect(bar.style.transform).not.toContain('scaleX(0)');
    for (const row of firstRows()) expect(row.style.opacity).not.toBe('0');
    expect(document.querySelectorAll('.exhibit rect[style*="scaleY(0)"]')).toHaveLength(0);
  });

  it('shows the final state at once under reduced motion', async () => {
    reduceMotion();
    mountTab('flags-reduced');
    await heatmap();
    expect(document.querySelector('.heat-veil')).toBeNull();
    for (const bar of reasonBars()) expect(bar.style.transform).not.toContain('scaleX(0)');
    for (const row of firstRows()) expect(row.style.opacity).not.toBe('0');
    expect(document.querySelectorAll('.exhibit rect[style*="scaleY(0)"]')).toHaveLength(0);
  });
});
