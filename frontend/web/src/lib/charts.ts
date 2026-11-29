// Pure ECharts option builders for the Data tab: rows and a token map in, an option out.
// Tooltips use richText rendering and formatters return plain strings, so no server text is ever parsed as HTML.
import type { EChartsCoreOption } from 'echarts/core';
import { fmt } from '@/lib/format';
import type { TokenName } from '@/lib/tokens';
import type { DaysRow, SpendRow, VendorRow } from '@/lib/types';

export type Tokens = Record<TokenName, string>;

const ANIM_MS = 400;
const ANIM_DELAY_STEP_MS = 8;
const ANIM_DELAY_CAP_MS = 240;
const SECTOR_COLUMNS = 3;
const SECTOR_ROW_HEIGHT = 150;
const FONT_PX = 11;
const BAR_GAP_PX = 2;
const NARROW_PX = 520;
const TREEMAP_LABELLED = 6;
const TITLE_TOP_PX = 2;
const TITLE_BAND_PX = 26;
const AXIS_BAND_PX = 26;
const INSET_MANY_PCT = 9;
const INSET_ONE_PCT = 14;
const GRID_RIGHT_PCT = 2;

/** Entrance motion; the chart component switches animation off under reduced motion. */
export function entrance(stagger = true): Record<string, unknown> {
  return {
    animationDuration: ANIM_MS,
    animationEasing: 'cubicOut',
    animationDelay: stagger ? (idx: number) => Math.min(idx * ANIM_DELAY_STEP_MS, ANIM_DELAY_CAP_MS) : 0,
  };
}

const tooltip = (t: Tokens, formatter: (p: never) => string): Record<string, unknown> => ({
  trigger: 'item',
  renderMode: 'richText',
  confine: true,
  backgroundColor: t.surface,
  borderColor: t.rule,
  textStyle: { color: t.ink, fontSize: 12 },
  formatter,
});

const axisText = (t: Tokens) => ({ color: t['ink-3'], fontSize: FONT_PX });

/** Spend by sector: the sectors in `sectors` order, each month of `months` (missing months are 0). */
export interface SpendSeries { sector: string; values: number[] }

export function spendSeries(rows: SpendRow[], sectors: string[], months: string[]): SpendSeries[] {
  const byKey = new Map<string, number>();
  for (const r of rows) byKey.set(`${r.sector}|${r.month.slice(0, 7)}`, r.total_amount);
  return sectors.map((sector) => ({ sector, values: months.map((m) => byKey.get(`${sector}|${m}`) ?? 0) }));
}

export function spendMax(series: SpendSeries[]): number {
  return series.reduce((mx, s) => Math.max(mx, ...s.values), 0);
}

/** Columns for the small multiples: one when the container is narrow; width 0 means not measured yet. */
export function sectorColumns(width: number): number {
  return width > 0 && width < NARROW_PX ? 1 : SECTOR_COLUMNS;
}

export function spendHeight(sectorCount: number, columns = SECTOR_COLUMNS): number {
  return Math.ceil(sectorCount / columns) * SECTOR_ROW_HEIGHT;
}

/** Small multiples: one titled grid per sector, every y axis from 0 to the same maximum. */
export function spendOption(series: SpendSeries[], months: string[], t: Tokens, columns = SECTOR_COLUMNS): EChartsCoreOption {
  const max = spendMax(series) || 1;
  const cellW = 100 / columns;
  const inset = columns === 1 ? INSET_ONE_PCT : INSET_MANY_PCT;
  const at = (i: number) => ({ col: i % columns, row: Math.floor(i / columns) });
  const place = (i: number) => {
    const { col, row } = at(i);
    return {
      left: `${col * cellW + inset}%`, width: `${cellW - inset - GRID_RIGHT_PCT}%`,
      top: row * SECTOR_ROW_HEIGHT + TITLE_BAND_PX, height: SECTOR_ROW_HEIGHT - TITLE_BAND_PX - AXIS_BAND_PX,
    };
  };
  const bottom = (i: number) => i + columns >= series.length;
  return {
    ...entrance(false),
    tooltip: {
      trigger: 'axis',
      renderMode: 'richText',
      confine: true,
      backgroundColor: t.surface,
      borderColor: t.rule,
      textStyle: { color: t.ink, fontSize: 12 },
      formatter: (p: { axisValue: string; value: number; seriesName: string }[]) =>
        `${p[0]?.seriesName ?? ''}\n${fmt.month(p[0]?.axisValue ?? '')}: ${fmt.usd(p[0]?.value ?? 0)}`,
    },
    title: series.map((s, i) => ({
      text: s.sector, left: place(i).left, top: at(i).row * SECTOR_ROW_HEIGHT + TITLE_TOP_PX,
      textStyle: { color: t['ink-2'], fontSize: 12, fontWeight: 'normal' },
    })),
    grid: series.map((_, i) => ({ ...place(i), containLabel: false })),
    xAxis: series.map((_, i) => ({
      type: 'category', gridIndex: i, data: months, boundaryGap: false,
      axisLine: { lineStyle: { color: t.rule } }, axisTick: { show: false },
      axisLabel: {
        ...axisText(t), show: bottom(i), interval: Math.max(0, months.length - 2), formatter: (m: string) => fmt.month(m),
      },
    })),
    yAxis: series.map((_, i) => ({
      type: 'value', gridIndex: i, min: 0, max, interval: max / 2,
      splitLine: { lineStyle: { color: t.rule } },
      axisLabel: { ...axisText(t), show: at(i).col === 0, formatter: (v: number) => fmt.usdShort(v) },
    })),
    series: series.map((s, i) => ({
      type: 'line', name: s.sector, xAxisIndex: i, yAxisIndex: i, data: s.values, showSymbol: false,
      lineStyle: { width: 1.8, color: t[`sec-${(i % 9) + 1}` as TokenName] },
      itemStyle: { color: t[`sec-${(i % 9) + 1}` as TokenName] },
    })),
  };
}

/** Treemap of vendors: area is total spend; every block is the soft accent and only the largest are labelled. */
export function treemapOption(rows: VendorRow[], t: Tokens): EChartsCoreOption {
  const block = { color: t['accent-soft'], borderColor: t.surface, borderWidth: BAR_GAP_PX, gapWidth: BAR_GAP_PX };
  const labelled = new Set([...rows].sort((a, b) => b.total_amount - a.total_amount).slice(0, TREEMAP_LABELLED));
  return {
    ...entrance(),
    tooltip: tooltip(t, ((p: { data: { name: string; category: string; txns: number; value: number } }) =>
      `${p.data.name}\n${p.data.category}\n${fmt.count(p.data.txns, 'invoice')}\n${fmt.usd(p.data.value)}`) as never),
    series: [{
      type: 'treemap', roam: false, nodeClick: false, breadcrumb: { show: false },
      width: '100%', height: '100%', left: 0, top: 0, colorMappingBy: 'index', color: [t['accent-soft']],
      levels: [{ colorMappingBy: 'index', color: [t['accent-soft']], itemStyle: block }],
      itemStyle: block,
      label: {
        show: true, fontSize: FONT_PX, overflow: 'truncate', color: t.ink, fontWeight: 500,
        formatter: (p: { name: string; value: number }) => `${p.name}\n${fmt.usdShort(p.value)}`,
      },
      data: rows.map((r) => ({
        name: r.vendor_name, value: r.total_amount, category: r.category, txns: r.txn_count,
        ...(labelled.has(r) ? {} : { label: { show: false } }),
      })),
    }],
  };
}

export const daysLabel = (r: DaysRow): string => `${r.days_from} to ${r.days_to}`;

/** Histogram: one bar per payment-time bucket. */
export function daysOption(rows: DaysRow[], t: Tokens): EChartsCoreOption {
  return {
    ...entrance(),
    tooltip: tooltip(t, ((p: { name: string; value: number }) => `${p.name} days: ${fmt.count(p.value, 'invoice')}`) as never),
    grid: { left: 48, right: 8, top: 12, bottom: 44 },
    xAxis: {
      type: 'category', data: rows.map(daysLabel), name: 'Days to pay', nameLocation: 'middle', nameGap: 30,
      nameTextStyle: axisText(t), axisLabel: { ...axisText(t), interval: 'auto', hideOverlap: true },
      axisLine: { lineStyle: { color: t['ink-3'] } }, axisTick: { show: false },
    },
    yAxis: {
      type: 'value', splitLine: { lineStyle: { color: t.rule } },
      axisLabel: { ...axisText(t), formatter: (v: number) => fmt.int(v) },
    },
    series: [{
      type: 'bar', data: rows.map((r) => r.invoice_count), barCategoryGap: '8%', itemStyle: { color: t.accent },
    }],
  };
}

export interface Interval { value: number; low: number; high: number }
const INTERVAL_RE = /^\s*(-?\d+(?:\.\d+)?)\s*\[\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\]\s*$/;

/** Reads "0.168 [0.147, 0.192]"; null when the text has another shape. */
export function parseInterval(cell: string): Interval | null {
  const m = INTERVAL_RE.exec(cell);
  return m ? { value: Number(m[1]), low: Number(m[2]), high: Number(m[3]) } : null;
}

export interface ModelPoint { name: string; cell: string; interval: Interval | null; top: boolean }

/** Test AUPRC dots with 95% intervals on one 0 to 1 axis, and the base rate as a dashed line. */
export function modelOption(points: ModelPoint[], baseRate: number | null, t: Tokens): EChartsCoreOption {
  const drawn = points.map((p, i) => ({ p, i })).filter((x) => x.p.interval !== null);
  const color = (top: boolean) => (top ? t.accent : t['ink-2']);
  const markLine = baseRate === null ? undefined : {
    silent: true, symbol: 'none', lineStyle: { color: t['ink-3'], type: 'dashed' },
    label: { color: t['ink-2'], fontSize: FONT_PX, formatter: `base rate ${baseRate.toFixed(3)}` },
    data: [{ xAxis: baseRate }],
  };
  return {
    ...entrance(),
    tooltip: tooltip(t, ((p: { data: { cell: string; name: string } }) => `${p.data.name}: ${p.data.cell} (95% interval)`) as never),
    grid: { left: 150, right: 24, top: 28, bottom: 28 },
    xAxis: { type: 'value', min: 0, max: 1, interval: 0.25, splitLine: { lineStyle: { color: t.rule } }, axisLabel: axisText(t) },
    yAxis: { type: 'category', inverse: true, data: points.map((p) => p.name), axisTick: { show: false },
      axisLine: { lineStyle: { color: t['ink-3'] } }, axisLabel: { color: t['ink-2'], fontSize: 12 } },
    series: [
      {
        type: 'custom', silent: true, z: 1, data: drawn.map((x) => [x.p.interval!.low, x.p.interval!.high, x.i]),
        renderItem: (_: unknown, api: { value: (n: number) => number; coord: (v: number[]) => number[] }) => {
          const a = api.coord([api.value(0), api.value(2)]);
          const b = api.coord([api.value(1), api.value(2)]);
          return { type: 'line', shape: { x1: a[0], y1: a[1], x2: b[0], y2: b[1] },
            style: { stroke: color(points[api.value(2)]?.top ?? false), lineWidth: 2 } };
        },
      },
      {
        type: 'scatter', symbolSize: 9, z: 2, markLine,
        data: drawn.map((x) => ({ value: [x.p.interval!.value, x.i], name: x.p.name, cell: x.p.cell,
          itemStyle: { color: color(x.p.top), borderColor: t.surface, borderWidth: 2 } })),
      },
    ],
  };
}
