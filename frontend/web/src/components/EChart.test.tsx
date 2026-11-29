import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';

// Every chart the page makes, with each option it was given, in order; `real` hands the next charts to ECharts itself.
const charts = vi.hoisted(() => ({ made: [] as { options: Record<string, unknown>[] }[], real: false }));
vi.mock('@/lib/echarts', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/lib/echarts')>();
  return {
    echarts: {
      init: (...args: Parameters<typeof actual.echarts.init>) => {
        if (charts.real) return actual.echarts.init(...args);
        const chart = { options: [] as Record<string, unknown>[] };
        charts.made.push(chart);
        return {
          setOption: (o: Record<string, unknown>) => { chart.options.push(o); },
          resize: () => undefined, dispose: () => undefined, on: () => undefined, off: () => undefined,
        };
      },
    },
  };
});
vi.mock('@/tabs/Graph', () => ({ default: () => <div /> }));

import { EChart } from '@/components/EChart';
import { EntranceScope } from '@/lib/motion';
import { renderRecordedApp } from '@/test/live';
import { reduceMotion } from '@/test/reducedMotion';

const still = (o: Record<string, unknown>): boolean => o.animation === false;
const firstDraws = (from: number) => charts.made.slice(from).map((c) => c.options[0]);

beforeEach(() => { charts.made = []; charts.real = false; });

describe('EChart entrance, once per tab per session', () => {
  it('animates the Data tab on its first visit and draws its final state at once on a return', async () => {
    const user = userEvent.setup();
    await renderRecordedApp();
    await user.click(await screen.findByRole('tab', { name: 'Data' }));
    await waitFor(() => expect(charts.made.length).toBeGreaterThan(0));
    const firstVisit = firstDraws(0);
    expect(firstVisit.every((o) => o !== undefined && !still(o))).toBe(true);
    await user.click(screen.getByRole('tab', { name: 'Evidence' }));
    const back = charts.made.length;
    await user.click(screen.getByRole('tab', { name: 'Data' }));
    await waitFor(() => expect(charts.made.length - back).toBe(firstVisit.length));
    expect(firstDraws(back).every((o) => o !== undefined && still(o))).toBe(true);
  });

  it('animates a later change on a tab the person came back to', () => {
    const one = { series: [{ type: 'bar', data: [1] }] };
    const two = { series: [{ type: 'bar', data: [2] }] };
    const chart = <EChart option={one} ariaLabel="A chart" />;
    render(<EntranceScope name="later-change">{chart}</EntranceScope>).unmount();
    const view = render(<EntranceScope name="later-change">{chart}</EntranceScope>);
    const drawn = charts.made[1].options;
    expect(still(drawn[0])).toBe(true);
    view.rerender(<EntranceScope name="later-change"><EChart option={two} ariaLabel="A chart" /></EntranceScope>);
    expect(drawn).toHaveLength(2);
    expect(still(drawn[1])).toBe(false);
  });

  it('never animates under reduced motion, a first visit and a later change included', () => {
    reduceMotion();
    const view = render(<EntranceScope name="reduced"><EChart option={{ series: [] }} ariaLabel="A chart" /></EntranceScope>);
    view.rerender(<EntranceScope name="reduced"><EChart option={{ series: [{ type: 'bar' }] }} ariaLabel="A chart" /></EntranceScope>);
    expect(charts.made[0].options.map(still)).toEqual([true, true]);
  });
});

describe('EChart label', () => {
  it('keeps its own summary as the label once ECharts has drawn, so a screen reader hears that summary', () => {
    charts.real = true;
    const label = 'Days to pay: 7 paid invoices; the most common wait is 10 to 19 days.';
    const option = { xAxis: { type: 'category', data: ['0 to 9', '10 to 19'] }, yAxis: { type: 'value' }, series: [{ type: 'bar', data: [3, 4] }] };
    render(<EChart option={option} ariaLabel={label} />);
    const chart = screen.getByRole('img');
    expect(chart.querySelector('svg')).not.toBeNull();
    expect(chart).toHaveAttribute('aria-label', label);
  });
});
