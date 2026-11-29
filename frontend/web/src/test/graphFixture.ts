// The graph the view tests draw: the snapshot's default company neighbourhood, and the props of a view showing it.
import { vi } from 'vitest';
import { buildGraph, defaultFocus, RELATIONS, type GraphModel } from '@/lib/graph';
import { SNAPSHOT } from '@/lib/source';

export const KG = SNAPSHOT.kg;
export const FOCUS = defaultFocus(KG);

/** The default neighbourhood with every relation shown. */
export const RICH_MODEL: GraphModel = buildGraph(KG, { focus: FOCUS, sector: null, relations: RELATIONS, showAll: false }, null);

/** Props of a shown, active view drawing `model`, with an onSelect stand-in. */
export function viewProps(model: GraphModel) {
  return { model, selected: null, showAll: false, sectors: [] as string[], height: 400, onSelect: vi.fn(), active: true };
}
