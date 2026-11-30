import { describe, expect, it } from 'vitest';
import type { ChartSpec } from '@/lib/types';
import { categoryLabel, cellNumber, chartOption, type ChartTokens } from './chartOption';

const TOKENS: ChartTokens = { ink2: '#222', ink3: '#333', rule: '#ccc', surface: '#fff', series: ['#a00', '#0a0'] };

function spec(over: Partial<ChartSpec>): ChartSpec {
  return {
    chart_type: 'bar', title: 'Late payments', x_field: 'vendor', y_fields: ['amount'],
    data: [{ vendor: 'Acme', amount: 10 }, { vendor: 'Bolt', amount: '2.5' }, { vendor: 'Core', amount: 'n/a' }],
    ...over,
  };
}

type Series = { type: string; name: string; data: unknown[]; itemStyle: { color: string } };
type AxisOption = { xAxis: { data: string[] }; legend?: unknown; series: Series[] };
type PieOption = { series: { type: string; data: { name: string; value: number; itemStyle: { color: string } }[] }[] };

describe('cellNumber', () => {
  it.each([
    [12, 12],
    [Number.NaN, null],
    [Number.POSITIVE_INFINITY, null],
    ['12.5', 12.5],
    ['', null],
    ['   ', null],
    ['abc', null],
    [null, null],
    [undefined, null],
  ] as [number | string | null | undefined, number | null][])('reads %j as %j', (cell, value) => {
    expect(cellNumber(cell)).toBe(value);
  });
});

describe('categoryLabel', () => {
  it('numbers the rows from 1 when the spec names no x field', () => {
    const s = spec({ x_field: null });
    expect([0, 1, 2].map((i) => categoryLabel(s, i))).toEqual(['1', '2', '3']);
  });

  it('shows any x value as text, and a missing one as nothing', () => {
    const s = spec({ x_field: 'year', data: [{ year: 2023 }, { year: null }, {}] });
    expect([0, 1, 2].map((i) => categoryLabel(s, i))).toEqual(['2023', '', '']);
  });
});

describe('chartOption', () => {
  it('draws a bar chart with one series per y field, a gap for a cell that is no number, and no legend for one field', () => {
    const o = chartOption(spec({}), TOKENS) as unknown as AxisOption;
    expect(o.xAxis.data).toEqual(['Acme', 'Bolt', 'Core']);
    expect(o.series).toHaveLength(1);
    expect(o.series[0]).toMatchObject({ type: 'bar', name: 'amount', data: [10, 2.5, null], itemStyle: { color: '#a00' } });
    expect(o.legend).toBeUndefined();
  });

  it('draws a line chart with a legend and the next series colour when there are two y fields', () => {
    const o = chartOption(spec({ chart_type: 'line', y_fields: ['amount', 'count'] }), TOKENS) as unknown as AxisOption;
    expect(o.series.map((s) => s.type)).toEqual(['line', 'line']);
    expect(o.series.map((s) => s.itemStyle.color)).toEqual(['#a00', '#0a0']);
    expect(o.legend).toBeDefined();
  });

  it('draws a pie of the first y field, a cell that is no number as 0 and the colours in turn', () => {
    const o = chartOption(spec({ chart_type: 'pie' }), TOKENS) as unknown as PieOption;
    expect(o.series[0]?.type).toBe('pie');
    expect(o.series[0]?.data.map((d) => [d.name, d.value, d.itemStyle.color])).toEqual([
      ['Acme', 10, '#a00'], ['Bolt', 2.5, '#0a0'], ['Core', 0, '#a00'],
    ]);
  });

  it('colours every series with ink when the theme gives no series colours', () => {
    const o = chartOption(spec({}), { ...TOKENS, series: [] }) as unknown as AxisOption;
    expect(o.series[0]?.itemStyle.color).toBe('#222');
  });

  it('gives a table spec an empty option: it has no chart', () => {
    expect(chartOption(spec({ chart_type: 'table' }), TOKENS)).toEqual({});
  });
});
