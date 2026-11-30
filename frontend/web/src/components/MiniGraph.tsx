// A small drawing of one company and its vendors: dashed warn lines are late payments.
import { companyNode } from '@/lib/companies';
import { fmt } from '@/lib/format';
import type { KgShape } from '@/lib/types';

const W = 380;
const H = 230;
const RADIUS_X = 140;
const RADIUS_Y = 82;
const MAX_VENDORS = 12;
const LABEL_CHARS = 20;
const EDGE_WIDTH = 1.5;
const VENDOR_RADIUS = 5;
const COMPANY_RADIUS = 9;
const LABEL_ABOVE_PX = -9;
const LABEL_BELOW_PX = 17;
const TICKER_BELOW_PX = 24;

export interface MiniVendor { id: string; label: string; late: boolean }

const clip = (s: string): string => (s.length > LABEL_CHARS ? `${s.slice(0, LABEL_CHARS - 1)}…` : s);

/** The supplier and late-payment neighbours of the company in the graph, late ones first. */
export function miniVendors(kg: KgShape, ticker: string): MiniVendor[] {
  const node = companyNode(kg, ticker);
  if (!node) return [];
  const labels = new Map(kg.nodes.map((n) => [n.id, n.label]));
  const found = new Map<string, MiniVendor>();
  for (const e of kg.edges) {
    if (e.relation !== 'supplied_by' && e.relation !== 'pays_late_to') continue;
    const other = e.source === node.id ? e.target : e.target === node.id ? e.source : null;
    if (other === null) continue;
    const late = e.relation === 'pays_late_to' || (found.get(other)?.late ?? false);
    found.set(other, { id: other, label: labels.get(other) ?? other, late });
  }
  return [...found.values()].sort((a, b) => Number(b.late) - Number(a.late));
}

/** Draws at most 12 vendors and says so in its label when the list is cut. */
export function MiniGraph({ ticker, vendors: all }: { ticker: string; vendors: MiniVendor[] }) {
  const vendors = all.slice(0, MAX_VENDORS);
  const count = vendors.length < all.length ? `${vendors.length} of its ${all.length}` : `its ${all.length}`;
  const cx = W / 2;
  const cy = H / 2;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="chart" width="100%" role="img" aria-label={`${ticker} and ${count} ${fmt.word(all.length, 'vendor')}`}>
      {vendors.map((v, i) => {
        const a = (i / vendors.length) * Math.PI * 2 - Math.PI / 2;
        const x = cx + Math.cos(a) * RADIUS_X;
        const y = cy + Math.sin(a) * RADIUS_Y;
        return (
          <g key={v.id}>
            <line x1={cx} y1={cy} x2={x} y2={y} className={v.late ? 'edge edge-late' : 'edge'} strokeWidth={EDGE_WIDTH} />
            <circle cx={x} cy={y} r={VENDOR_RADIUS} className="node-v" />
            <text x={x} y={y + (y < cy ? LABEL_ABOVE_PX : LABEL_BELOW_PX)} textAnchor="middle" className="lbl"><title>{v.label}</title>{clip(v.label)}</text>
          </g>
        );
      })}
      <circle cx={cx} cy={cy} r={COMPANY_RADIUS} className="node-co" />
      <text x={cx} y={cy + TICKER_BELOW_PX} textAnchor="middle" className="lbl">{ticker}</text>
    </svg>
  );
}
