// The graph drawn on a plain 2D canvas: used when WebGL is missing.
import { useEffect, useMemo, useRef, useState } from 'react';
import { layout2d } from '@/lib/graph';
import { useThemeVersion } from '@/lib/tokens';
import { colorReader, type ViewProps } from './shared';

const DEFAULT_WIDTH = 640;
const HIT_RADIUS_PX = 14;
const MAX_RATIO = 2;
const NODE_RADIUS = { company: 6, vendor: 4, sector: 7 } as const;
const SELECTED_EXTRA = 3;
const EDGE_ALPHA = 0.45;
const LATE_EDGE_WIDTH = 2.5;
const LABEL_FONT = '12px system-ui, sans-serif';
const LABEL_OFFSET = 4;

type Point = { x: number; y: number };

function draw(ctx: CanvasRenderingContext2D, p: ViewProps, pos: Map<string, Point>, el: HTMLElement, w: number): void {
  ctx.clearRect(0, 0, w, p.height);
  ctx.lineWidth = 1;
  const colors = colorReader(el);
  // Late-payment edges are drawn after the others so they stay on top.
  const edges = [...p.model.edges.filter((e) => e.relation !== 'pays_late_to'), ...p.model.edges.filter((e) => e.relation === 'pays_late_to')];
  for (const e of edges) {
    const a = pos.get(e.source);
    const b = pos.get(e.target);
    if (!a || !b) continue;
    ctx.globalAlpha = e.relation === 'pays_late_to' ? 1 : EDGE_ALPHA;
    ctx.lineWidth = e.relation === 'pays_late_to' ? LATE_EDGE_WIDTH : 1;
    ctx.strokeStyle = colors.relation(e.relation);
    ctx.beginPath();
    ctx.moveTo(a.x, a.y);
    ctx.lineTo(b.x, b.y);
    ctx.stroke();
  }
  ctx.globalAlpha = 1;
  ctx.font = LABEL_FONT;
  ctx.textBaseline = 'middle';
  for (const n of p.model.nodes) {
    const at = pos.get(n.id);
    if (!at) continue;
    const sel = n.id === p.selected;
    const r = NODE_RADIUS[n.type] + (sel ? SELECTED_EXTRA : 0);
    ctx.fillStyle = colors.node(n, p.sectors);
    ctx.strokeStyle = colors.token(sel ? 'accent' : n.late ? 'warn' : 'surface');
    ctx.lineWidth = sel || n.late ? 2 : 1;
    ctx.beginPath();
    ctx.arc(at.x, at.y, r, 0, Math.PI * 2);
    ctx.fill();
    ctx.stroke();
    if (!n.labelOn) continue;
    ctx.fillStyle = colors.token('ink');
    ctx.fillText(n.label, at.x + r + LABEL_OFFSET, at.y);
  }
}

export function nearestNode(pos: Map<string, Point>, x: number, y: number): string | null {
  let best: string | null = null;
  let bestD = HIT_RADIUS_PX;
  for (const [id, at] of pos) {
    const d = Math.hypot(at.x - x, at.y - y);
    if (d <= bestD) { best = id; bestD = d; }
  }
  return best;
}

export default function GraphCanvas(props: ViewProps) {
  const { model, height, onSelect } = props;
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [width, setWidth] = useState(DEFAULT_WIDTH);
  const theme = useThemeVersion();
  const pos = useMemo(() => layout2d(model, width, height), [model, width, height]);

  useEffect(() => {
    const el = box.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => { if (el.clientWidth > 0) setWidth(el.clientWidth); });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    const cv = canvas.current;
    const ctx = cv?.getContext('2d') ?? null;
    if (!cv || !ctx) return;
    const ratio = Math.min(window.devicePixelRatio || 1, MAX_RATIO);
    cv.width = Math.round(width * ratio);
    cv.height = Math.round(height * ratio);
    ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
    draw(ctx, props, pos, cv, width);
  }, [props, pos, width, height, theme]);

  const pick = (ev: React.MouseEvent<HTMLCanvasElement>): void => {
    const rect = ev.currentTarget.getBoundingClientRect();
    const scale = rect.width > 0 ? width / rect.width : 1;
    const id = nearestNode(pos, (ev.clientX - rect.left) * scale, (ev.clientY - rect.top) * scale);
    if (id !== null) onSelect(id);
  };

  return (
    <div ref={box} style={{ width: '100%' }}>
      <canvas
        ref={canvas}
        aria-label="Knowledge graph, drawn in 2D"
        role="img"
        style={{ width: '100%', height, display: 'block', cursor: 'pointer' }}
        onClick={pick}
      />
    </div>
  );
}
