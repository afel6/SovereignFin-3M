// Company facts read from the knowledge-graph shape.
import type { KgNode, KgShape } from '@/lib/types';

const TICKER_REF = /^tickers\.csv:([A-Z]{1,5}(?:-[A-Z])?)$/;

/** Node id of each company -> its ticker, from the sector edges' source_ref. */
export function companyTickers(kg: KgShape): Map<string, string> {
  const out = new Map<string, string>();
  for (const edge of kg.edges) {
    if (edge.relation !== 'operates_in_sector') continue;
    const match = TICKER_REF.exec(edge.source_ref);
    if (match) out.set(edge.source, match[1]);
  }
  return out;
}

/** Ticker -> company name (the node label). */
export function companyNames(kg: KgShape): Map<string, string> {
  const byId = new Map(kg.nodes.map((n) => [n.id, n]));
  const out = new Map<string, string>();
  for (const [id, ticker] of companyTickers(kg)) {
    const node = byId.get(id);
    if (node) out.set(ticker, node.label);
  }
  return out;
}

export function companyNode(kg: KgShape, ticker: string): KgNode | undefined {
  for (const [id, t] of companyTickers(kg)) {
    if (t === ticker) return kg.nodes.find((n) => n.id === id);
  }
  return undefined;
}
