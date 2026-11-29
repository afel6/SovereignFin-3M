import { describe, expect, it } from 'vitest';
import { sectorColumns, spendHeight, spendOption, spendSeries, treemapOption, type Tokens } from '@/lib/charts';
import { fmt } from '@/lib/format';
import type { VendorRow } from '@/lib/types';

const NAMES = ['bg', 'surface', 'surface-2', 'ink', 'ink-2', 'ink-3', 'rule', 'accent', 'accent-soft', 'risk', 'risk-soft',
  'warn', 'warn-soft', 'ok', 'ok-soft', 'heat-0', 'heat-1', 'heat-2', 'heat-3', 'heat-4', 'heat-5',
  'sec-1', 'sec-2', 'sec-3', 'sec-4', 'sec-5', 'sec-6', 'sec-7', 'sec-8', 'sec-9'];
const tokens = Object.fromEntries(NAMES.map((n, i) => [n, `#${(0x100000 + i * 0x111).toString(16)}`])) as Tokens;
const allowed = new Set(Object.values(tokens));

function colourStrings(node: unknown, found: string[] = []): string[] {
  if (typeof node === 'string' && /^(#|rgb)/.test(node)) found.push(node);
  else if (node && typeof node === 'object') Object.values(node).forEach((v) => colourStrings(v, found));
  return found;
}

const months = ['2024-01', '2024-02', '2024-03'];
const sectors = Array.from({ length: 9 }, (_, i) => `Sector ${i}`);
const series = spendSeries([{ sector: 'Sector 3', month: '2024-02-01', total_amount: 900 } as never], sectors, months);

const vendors = Array.from({ length: 12 }, (_, i) => ({
  vendor_name: `Vendor ${i}`, category: 'Parts', country: 'US', txn_count: 5, total_amount: 1000 - i * 50, total_rows: 12,
})) as unknown as VendorRow[];

describe('chart options use token colours only', () => {
  it('spend option', () => {
    const found = colourStrings(spendOption(series, months, tokens));
    expect(found.length).toBeGreaterThan(0);
    expect(found.filter((c) => !allowed.has(c))).toEqual([]);
  });
  it('treemap option', () => {
    const found = colourStrings(treemapOption(vendors, tokens));
    expect(found.length).toBeGreaterThan(0);
    expect(found.filter((c) => !allowed.has(c))).toEqual([]);
  });
  it('treemap labels only the largest blocks and sets a level colour', () => {
    const s = (treemapOption(vendors, tokens) as { series: { data: { label?: { show: boolean } }[]; levels: unknown[] }[] }).series[0]!;
    expect(s.levels.length).toBeGreaterThan(0);
    expect(s.data.filter((d) => d.label?.show === false).length).toBeGreaterThan(0);
    expect(s.data[0]!.label?.show).not.toBe(false);
  });
});

describe('treemap label', () => {
  it('shows a vendor name with braces as typed, in a plain string with no rich text', () => {
    const rows = [{ ...vendors[0]!, vendor_name: '{x|evil}', total_amount: 1000 }];
    const s = (treemapOption(rows, tokens) as { series: { label: { formatter: (p: unknown) => string; rich?: unknown } }[] }).series[0]!;
    expect(s.label.formatter({ name: '{x|evil}', value: 1000 })).toBe(`{x|evil}\n${fmt.usdShort(1000)}`);
    expect('rich' in s.label).toBe(false);
  });
});

describe('spendOption', () => {
  const o = spendOption(series, months, tokens) as {
    yAxis: { max: number; axisLabel: { show: boolean } }[]; xAxis: { axisLabel: { show: boolean } }[]; grid: unknown[];
  };
  it('shares one y max across all grids', () => {
    expect(o.grid).toHaveLength(9);
    expect(new Set(o.yAxis.map((a) => a.max)).size).toBe(1);
    expect(o.yAxis[0]!.max).toBe(900);
  });
  it('shows y labels in the left column and x labels in the bottom row only', () => {
    expect(o.yAxis.map((a) => a.axisLabel.show)).toEqual([true, false, false, true, false, false, true, false, false]);
    expect(o.xAxis.map((a) => a.axisLabel.show)).toEqual([false, false, false, false, false, false, true, true, true]);
  });
  it('stacks in one column when narrow', () => {
    const one = spendOption(series, months, tokens, 1) as { yAxis: { axisLabel: { show: boolean } }[] };
    expect(one.yAxis.every((a) => a.axisLabel.show)).toBe(true);
    expect(spendHeight(9, 3)).toBe(450);
    expect(spendHeight(9, 1)).toBe(1350);
  });
  it('picks columns from width', () => {
    expect(sectorColumns(400)).toBe(1);
    expect(sectorColumns(760)).toBe(3);
    expect(sectorColumns(0)).toBe(3);
  });
});
