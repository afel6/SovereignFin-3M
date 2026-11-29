import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import type { AppState } from '@/app/context';
import { SNAPSHOT } from '@/lib/source';
import RedFlags from '@/tabs/RedFlags';
import { renderInApp } from '@/test/renderInApp';

vi.mock('@/components/EChart', () => ({
  EChart: (p: { ariaLabel: string }) => <div role="img" aria-label={p.ariaLabel} />,
}));

const TOTALS = SNAPSHOT.summary.totals.rows[0];
const MONTHS = 24;
const SHOWN_COMPANIES = 20;
const TABLE_ROWS = SNAPSHOT.redflags.top_flags.rows.length;

function renderTab(): AppState {
  return renderInApp(<RedFlags />).state;
}

const heatmap = () => screen.findByRole('table', { name: /per company and invoice month/i });

describe('Red flags tab with the committed snapshot', () => {
  it('says the flagged count in the h1', async () => {
    renderTab();
    expect(TOTALS.flagged_count).toBe(2512);
    const h1 = await screen.findByRole('heading', { level: 1 });
    expect(h1).toHaveAccessibleName('2,512 invoices flagged as possible fraud');
  });

  it('shows 20 company rows with 24 month cells, and all companies on request', async () => {
    renderTab();
    const table = await heatmap();
    const rows = within(table).getAllByRole('rowheader');
    expect(rows).toHaveLength(SHOWN_COMPANIES);
    for (const th of rows) expect(th.closest('tr')!.querySelectorAll('td.c')).toHaveLength(MONTHS);
    await userEvent.click(screen.getByRole('button', { name: `Show all ${TOTALS.company_count} companies` }));
    expect(within(table).getAllByRole('rowheader')).toHaveLength(TOTALS.company_count);
  });

  it('titles the heatmap by invoice month and draws no window band without month_basis', async () => {
    renderTab();
    await heatmap();
    expect(screen.getByRole('heading', { name: /invoice month/ })).toBeInTheDocument();
    expect(screen.queryByText(/Training window/)).not.toBeInTheDocument();
  });

  it('counts the table rows and prints scores with four decimals, never 1.0000', async () => {
    renderTab();
    expect(await screen.findByText(`Showing ${TABLE_ROWS} of 2,512 flagged invoices, highest score first`)).toBeInTheDocument();
    const scores = screen.getAllByText(/^\d\.\d{4}$/);
    expect(scores.length).toBeGreaterThan(0);
    expect(scores.map((n) => n.textContent)).not.toContain('1.0000');
  });

  it('opens the company of a clicked ticker', async () => {
    const state = renderTab();
    const ticker = SNAPSHOT.redflags.top_flags.rows[0].ticker;
    await heatmap();
    const buttons = screen.getAllByRole('button', { name: ticker });
    await userEvent.click(buttons[buttons.length - 1]);
    expect(state.openCompany).toHaveBeenCalledTimes(1);
    expect(vi.mocked(state.openCompany).mock.calls[0][0]).toBe(ticker);
  });
});
