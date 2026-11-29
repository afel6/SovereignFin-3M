import { useEffect, useRef } from 'react';
import type { EChartsCoreOption, ECharts } from 'echarts/core';
import { echarts } from '@/lib/echarts';
import { useReducedMotion } from '@/lib/motion';
import { useThemeVersion } from '@/lib/tokens';

const DEFAULT_HEIGHT = 280;

export interface EChartProps {
  option: EChartsCoreOption;
  ariaLabel: string;
  height?: number;
  onEvents?: Record<string, (params: unknown) => void>;
}

/** One ECharts chart drawn as SVG; resizes with its box and is disposed when it leaves the page. */
export function EChart({ option, ariaLabel, height = DEFAULT_HEIGHT, onEvents }: EChartProps) {
  const box = useRef<HTMLDivElement>(null);
  const chart = useRef<ECharts | null>(null);
  const reduced = useReducedMotion();
  const themeVersion = useThemeVersion();

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const c = echarts.init(el, undefined, { renderer: 'svg' });
    chart.current = c;
    const observer = new ResizeObserver(() => c.resize());
    observer.observe(el);
    return () => {
      observer.disconnect();
      c.dispose();
      chart.current = null;
    };
  }, []);

  useEffect(() => {
    const merged = { ...option, aria: { enabled: true }, ...(reduced ? { animation: false } : {}) };
    chart.current?.setOption(merged, true);
  }, [option, reduced, themeVersion]);

  useEffect(() => {
    const c = chart.current;
    if (!c || !onEvents) return;
    const entries = Object.entries(onEvents);
    for (const [name, fn] of entries) c.on(name, fn);
    return () => { for (const [name, fn] of entries) c.off(name, fn); };
  }, [onEvents]);

  return <div ref={box} role="img" aria-label={ariaLabel} style={{ width: '100%', height }} />;
}
