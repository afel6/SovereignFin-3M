// What the three graph views (3D, flat, canvas) share: props, relation words and node colours.
import type { TokenName } from '@/lib/tokens';
import type { GraphModel, ViewNode } from '@/lib/graph';
import type { Relation } from '@/lib/types';

export interface ViewProps {
  model: GraphModel;
  selected: string | null;
  showAll: boolean;
  /** Company sectors in alphabetical order; a company's colour is its index here. */
  sectors: readonly string[];
  /** Height of the drawing area in CSS pixels. */
  height: number;
  onSelect: (id: string) => void;
  /** False while the graph tab is hidden (or this view is hidden behind the other one). */
  active: boolean;
  /** Node positions of the 3D layout, written by the 3D view, so the flat view can start from the same shape. */
  positions?: { current: ReadonlyMap<string, { x?: number; y?: number }> };
  /** Called once the view has drawn (or fallen back to the canvas view): a crossfade to it waits for this. */
  onReady?: () => void;
}

/** The node whose neighbourhood stays lit: the hovered node while there is one, else the selected node. */
export function litNode(hovered: string | null, selected: string | null): string | null {
  return hovered ?? selected;
}

export const RELATION_LABEL: Record<Relation, string> = {
  supplied_by: 'Supplied by',
  pays_late_to: 'Pays late to',
  shares_vendor_with: 'Shares a vendor with',
  operates_in_sector: 'Operates in sector',
};

export const RELATION_WORDS: Record<Relation, string> = {
  supplied_by: 'is supplied by',
  pays_late_to: 'pays late to',
  shares_vendor_with: 'shares a vendor with',
  operates_in_sector: 'operates in',
};

export const RELATION_TOKEN: Record<Relation, TokenName> = {
  supplied_by: 'ink-3',
  pays_late_to: 'warn',
  shares_vendor_with: 'accent',
  operates_in_sector: 'ink',
};

const SECTOR_TOKENS = 9;

export function nodeToken(node: ViewNode, sectors: readonly string[]): TokenName {
  if (node.type === 'vendor') return 'ink-3';
  if (node.type === 'sector') return 'ink';
  const idx = Math.max(0, sectors.indexOf(node.sector ?? ''));
  return `sec-${Math.min(SECTOR_TOKENS, idx + 1)}` as TokenName;
}

export interface ColorReader {
  node: (node: ViewNode, sectors: readonly string[]) => string;
  relation: (relation: Relation) => string;
  token: (name: TokenName) => string;
}

/** Reads token colours from `el`: the style is computed once and each token is looked up once. */
export function colorReader(el?: Element): ColorReader {
  const style = getComputedStyle(el ?? document.documentElement);
  const cache = new Map<TokenName, string>();
  const token = (name: TokenName): string => {
    let value = cache.get(name);
    if (value === undefined) {
      value = style.getPropertyValue(`--${name}`).trim();
      cache.set(name, value);
    }
    return value;
  };
  return {
    node: (node, sectors) => token(nodeToken(node, sectors)),
    relation: (relation) => token(RELATION_TOKEN[relation]),
    token,
  };
}
