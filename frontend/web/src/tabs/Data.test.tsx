import { render, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { claimText, PENDING_TEXT } from '@/lib/claims';
import { fmt } from '@/lib/format';
import { SNAPSHOT } from '@/lib/source';
import Data from '@/tabs/Data';
import { DaysPanel } from '@/tabs/data/DaysPanel';
import { firstIncompleteMonth, LatePanel } from '@/tabs/data/LatePanel';
import { renderInApp } from '@/test/renderInApp';

vi.mock('@/components/EChart', () => ({
  EChart: (p: { ariaLabel: string }) => <div role="img" aria-label={p.ariaLabel} />,
}));

const claims = SNAPSHOT.results.claims;
const SHOWN = [
  'rdl.test.gbdt.auprc', 'rdl.test.gnn.auprc', 'rdl.test.rules.auprc',
  'core.10k.system.numeric_match', 'core.10k.baseline.numeric_match',
];

async function renderData(): Promise<HTMLElement> {
  const out = renderInApp(<Data />);
  await waitFor(() => expect(out.container.querySelectorAll('section.panel').length).toBeGreaterThan(0));
  await waitFor(() => expect(out.container.querySelectorAll('[data-claim]').length).toBeGreaterThan(0));
  return out.container;
}

describe('Data tab claims', () => {
  it('every claim element shows exactly the claim text, and non-pending ones the expected value', async () => {
    const c = await renderData();
    for (const el of Array.from(c.querySelectorAll('[data-claim]'))) {
      const claim = claims.find((x) => x.name === el.getAttribute('data-claim'));
      expect(claim, el.getAttribute('data-claim') ?? '').toBeDefined();
      expect(el.textContent).toBe(claimText(claim));
      if (claim?.pending === false) expect(el.textContent).toBe(claim.expected);
      if (claim?.pending) expect(el.textContent).toBe(PENDING_TEXT);
    }
  });
  it('shows the headline claims', async () => {
    const c = await renderData();
    const names = new Set(Array.from(c.querySelectorAll('[data-claim]')).map((e) => e.getAttribute('data-claim')));
    for (const n of SHOWN) expect(names.has(n), n).toBe(true);
  });
  it('never shows TODO and every panel names its source', async () => {
    const c = await renderData();
    expect(c.textContent).not.toContain('TODO');
    const panels = Array.from(c.querySelectorAll('section.panel'));
    expect(panels.length).toBeGreaterThan(0);
    for (const p of panels) expect(p.textContent).toContain('Source:');
  });
});

describe('Late payment panel', () => {
  const late = SNAPSHOT.data.late_rate;
  const cellOf = (c: HTMLElement, sector: string, month: string): HTMLElement => {
    const cell = Array.from(c.querySelectorAll<HTMLElement>('table.d-late td.c'))
      .find((td) => td.title.startsWith(`${sector}, ${fmt.month(month)}:`));
    if (!cell) throw new Error(`no cell for ${sector} ${month}`);
    return cell;
  };

  it.each([
    ['Consumer Discretionary', '2022-01', 71, 1235, '5.7%'],
    ['Energy', '2023-06', 3, 74, '4.1%'],
    ['Real Estate', '2022-09', 1, 69, '1.4%'],
  ])('shows %s in %s as late_count / paid_count (%i of %i is %s), as the All column does', async (sector, month, lateN, paid, pct) => {
    const row = late.rows.find((r) => r.sector === sector && r.month.startsWith(month))!;
    expect([row.late_count, row.paid_count]).toEqual([lateN, paid]);
    const cell = cellOf(await renderData(), sector, month);
    expect(cell.querySelector('.sr')?.textContent).toBe(pct);
    expect(cell.title).toBe(`${sector}, ${fmt.month(month)}: ${lateN} of ${fmt.int(paid)} paid late, ${pct}`);
  });

  // 1 of 10 paid late before Mar 2023 and 5 of 10 from then on, so the All share shows which months it left out.
  const energy = (months: string[]) => months.map((m) => {
    const lateCount = m < '2023-03' ? 1 : 5;
    return { sector: 'Energy', month: `${m}-01`, invoice_count: 10, paid_count: 10, late_count: lateCount, late_rate: lateCount / 10 };
  });
  const ROW_MONTHS = ['2023-01', '2023-02', '2023-03', '2023-04', '2023-06'];
  // The axis runs a month past the last row: the data still ends on Jun 30.
  const AXIS = ['2023-01', '2023-02', '2023-03', '2023-04', '2023-05', '2023-06', '2023-07'];
  const hatchedOf = (c: HTMLElement): string[] => AXIS.filter((m) => cellOf(c, 'Energy', m).classList.contains('d-inc'));

  it('hatches the months from the one whose invoices could not be late by the end of the late-rate data', () => {
    // Data ending on Jun 30, 2023: 90-day terms plus the query's 15 days of grace reach back to Mar 17.
    const panel = { ...late, params: { min_days_late: 15 }, rows: energy(ROW_MONTHS) };
    const { container } = render(<LatePanel panel={panel} sectors={['Energy']} months={AXIS} />);
    expect(hatchedOf(container)).toEqual(['2023-03', '2023-04', '2023-05', '2023-06', '2023-07']);
    expect(container.textContent).toContain('Months from Mar 2023 on are hatched');
    expect(container.textContent).toContain('plus the 15-day grace, some invoices could not be late by Jun 30, 2023, the end of the data');
    expect(container.textContent).toContain('Late means paid more than 15 days after the due date.');
    // The All share leaves the hatched months out: 2 of 20, not the 17 of 50 of every month.
    expect(container.querySelector('td.tot')?.textContent).toBe('10.0%');
  });

  it('takes the grace from the query parameters the snapshot records', () => {
    // 90 + 45 days before Jun 30, 2023 is Feb 15.
    const panel = { ...late, params: { min_days_late: 45 }, rows: energy(ROW_MONTHS) };
    const { container } = render(<LatePanel panel={panel} sectors={['Energy']} months={AXIS} />);
    expect(hatchedOf(container)).toEqual(['2023-02', '2023-03', '2023-04', '2023-05', '2023-06', '2023-07']);
    expect(container.textContent).toContain('plus the 45-day grace');
    expect(container.textContent).toContain('Late means paid more than 45 days after the due date.');
  });

  it('makes no claim about late days or incomplete months when the snapshot records no grace', () => {
    const panel = { ...late, params: {}, rows: energy(ROW_MONTHS) };
    const { container } = render(<LatePanel panel={panel} sectors={['Energy']} months={AXIS} />);
    expect(hatchedOf(container)).toEqual([]);
    expect(container.textContent).not.toMatch(/hatched|grace|Late means|Incomplete month/);
    expect(container.querySelector('.legend .d-inc')).toBeNull();
    // Every month counts in the All share: 17 of 50, not the 2 of 20 a cut at a 15-day grace would leave.
    expect(container.querySelector('td.tot')?.textContent).toBe('34.0%');
    expect(container.textContent).toContain('Across all months, 34.0% of paid invoices (17 of 50) were late.');
  });

  it('states the 15-day grace the committed snapshot records', async () => {
    expect(late.params).toMatchObject({ min_days_late: 15 });
    const c = await renderData();
    expect(c.textContent).toContain('Late means paid more than 15 days after the due date.');
  });

  it('colours a cell by late_count / paid_count, not by the rounded late_rate: 49 of 1,000 is under 5%', () => {
    const rows = [{ sector: 'Energy', month: '2023-01-01', invoice_count: 1000, paid_count: 1000, late_count: 49, late_rate: 0.05 }];
    const { container } = render(<LatePanel panel={{ ...late, rows }} sectors={['Energy']} months={['2023-01']} />);
    const cell = cellOf(container, 'Energy', '2023-01');
    expect(cell).toHaveClass('d-b3');
    expect(cell).not.toHaveClass('d-b4');
  });

  it('starts the hatching at Sep 2023 for the committed data, which ends in Dec 2023', () => {
    expect(firstIncompleteMonth('2023-12-31', 15)).toBe('2023-09');
    expect(firstIncompleteMonth('2023-06-30', 15)).toBe('2023-03');
    expect(firstIncompleteMonth('2023-06-30', 45)).toBe('2023-02');
  });
});

describe('Show the numbers tables', () => {
  const table = (c: HTMLElement, caption: string): HTMLTableElement => {
    const found = Array.from(c.querySelectorAll('details table')).find((t) => t.querySelector('caption')?.textContent === caption);
    if (!found) throw new Error(`no table "${caption}"`);
    return found as HTMLTableElement;
  };
  const cells = (t: HTMLTableElement, col: number): string[] =>
    Array.from(t.querySelectorAll('tbody tr')).map((tr) => tr.children[col]?.textContent ?? '');

  it('groups the invoice counts in thousands, as the amounts are', async () => {
    const c = await renderData();
    const days = SNAPSHOT.data.days_to_pay.rows;
    const vendors = SNAPSHOT.data.top_vendors.rows;
    expect(days.some((r) => r.invoice_count >= 1000)).toBe(true);
    expect(vendors.some((r) => r.txn_count >= 1000)).toBe(true);
    expect(cells(table(c, 'Paid invoices per days-to-pay bucket'), 1)).toEqual(days.map((r) => fmt.int(r.invoice_count)));
    expect(cells(table(c, 'Vendors with the most spend'), 3)).toEqual(vendors.map((r) => fmt.int(r.txn_count)));
  });
});

describe('Panel notes', () => {
  const noteOf = (c: HTMLElement, text: RegExp): string => {
    const note = Array.from(c.querySelectorAll('p.note')).find((p) => text.test(p.textContent ?? ''));
    if (!note) throw new Error(`no note matching ${String(text)}`);
    return note.textContent ?? '';
  };
  const days = SNAPSHOT.data.days_to_pay;
  const bucket = (from: number, to: number, count: number) => ({ days_from: from, days_to: to, invoice_count: count, total_amount: count });

  it('keeps a space between the two sentences of the spend note', async () => {
    const c = await renderData();
    expect(noteOf(c, /Months with no invoices/)).toMatch(/a taller line means more spend\. Months with no invoices count as \$0\.$/);
  });

  it('names the bucket width the rows carry, counting both ends, when the snapshot records none', () => {
    const { container } = render(<DaysPanel panel={{ ...days, params: {}, rows: [bucket(0, 9, 3), bucket(10, 19, 4)] }} />);
    expect(noteOf(container, /counted from/)).toBe('7 paid invoices, counted from invoice date to payment date, in 10-day buckets.');
  });

  it('names the bucket width the query parameters record when the rows span it', () => {
    const rows = [bucket(0, 9, 3), bucket(10, 19, 4)];
    const view = render(<DaysPanel panel={{ ...days, params: { bucket_days: 10 }, rows }} />);
    expect(noteOf(view.container, /counted from/)).toMatch(/, in 10-day buckets\.$/);
    view.unmount();
    // A recorded width the rows do not span is no claim.
    const other = render(<DaysPanel panel={{ ...days, params: { bucket_days: 5 }, rows }} />);
    expect(noteOf(other.container, /counted from/)).toBe('7 paid invoices, counted from invoice date to payment date.');
  });

  it('names five-day buckets for the committed rows, each five days wide', async () => {
    expect(days.rows.every((r) => r.days_to - r.days_from === 4)).toBe(true);
    expect(days.params).toMatchObject({ bucket_days: 5 });
    const c = await renderData();
    expect(noteOf(c, /counted from/)).toMatch(/, in 5-day buckets\.$/);
  });

  it('names no width when the buckets differ in width, or when there are none', () => {
    const view = render(<DaysPanel panel={{ ...days, params: {}, rows: [bucket(0, 4, 1), bucket(5, 14, 1)] }} />);
    expect(noteOf(view.container, /counted from/)).toBe('2 paid invoices, counted from invoice date to payment date.');
    view.unmount();
    const none = render(<DaysPanel panel={{ ...days, rows: [] }} />);
    expect(noteOf(none.container, /counted from/)).toBe('0 paid invoices, counted from invoice date to payment date.');
  });
});
