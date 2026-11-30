// Builds the ECharts option for an agent reply's chart from its ChartSpec; colours come in as a token map.
import type { EChartsCoreOption } from 'echarts/core';
import type { ChartSpec, ChartValue } from '@/lib/types';

export interface ChartTokens {
  ink2: string;
  ink3: string;
  rule: string;
  surface: string;
  /** Series colours in order; the first is the accent. */
  series: string[];
}

const FONT_SIZE = 12;
const GRID = { left: 8, right: 16, top: 24, bottom: 8, containLabel: true } as const;

/** A numeric cell as a number; anything else (null, text, NaN) is a gap. */
export function cellNumber(v: ChartValue | undefined): number | null {
  if (typeof v === 'number') return Number.isFinite(v) ? v : null;
  if (typeof v === 'string' && v.trim() !== '') {
    const n = Number(v);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

/** The label of a category: always text, whatever type the server sent. */
export function categoryLabel(spec: ChartSpec, i: number): string {
  const v = spec.x_field === null ? i + 1 : spec.data[i]?.[spec.x_field];
  return String(v ?? '');
}

function colour(t: ChartTokens, i: number): string {
  return t.series[i % Math.max(1, t.series.length)] ?? t.ink2;
}

function pieOption(spec: ChartSpec, t: ChartTokens): EChartsCoreOption {
  const field = spec.y_fields[0] ?? '';
  const data = spec.data.map((row, i) => ({
    name: categoryLabel(spec, i),
    value: cellNumber(row[field]) ?? 0,
    itemStyle: { color: colour(t, i) },
  }));
  return {
    tooltip: { trigger: 'item', renderMode: 'richText' },
    legend: { bottom: 0, textStyle: { color: t.ink2, fontSize: FONT_SIZE } },
    series: [{ type: 'pie', name: field, radius: '60%', data, label: { color: t.ink2, fontSize: FONT_SIZE } }],
  };
}

function axisOption(spec: ChartSpec, t: ChartTokens): EChartsCoreOption {
  const labels = spec.data.map((_, i) => categoryLabel(spec, i));
  const axisText = { color: t.ink2, fontSize: FONT_SIZE };
  return {
    tooltip: { trigger: 'axis', renderMode: 'richText' },
    legend: spec.y_fields.length > 1 ? { top: 0, textStyle: axisText } : undefined,
    grid: GRID,
    xAxis: { type: 'category', data: labels, axisLabel: axisText, axisLine: { lineStyle: { color: t.rule } } },
    yAxis: { type: 'value', axisLabel: axisText, splitLine: { lineStyle: { color: t.rule } } },
    series: spec.y_fields.map((field, i) => ({
      type: spec.chart_type === 'line' ? 'line' : 'bar',
      name: field,
      data: spec.data.map((row) => cellNumber(row[field])),
      itemStyle: { color: colour(t, i) },
      lineStyle: { color: colour(t, i) },
    })),
  };
}

/** The option for a bar, line or pie chart; a 'table' spec has no chart and gets an empty option. */
export function chartOption(spec: ChartSpec, tokens: ChartTokens): EChartsCoreOption {
  if (spec.chart_type === 'pie') return pieOption(spec, tokens);
  if (spec.chart_type === 'table') return {};
  return axisOption(spec, tokens);
}
