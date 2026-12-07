// The graph-only view wears the finance Console's colours and type: each app token it sets holds the value of the
// Console token named beside it, in frontend/finance-preview/src/style.css, in both themes.
import { describe, expect, it } from 'vitest';
import { readSource } from '@/test/readSource';

const VIEW = readSource('src/styles/graph-view.css');
const CONSOLE = readSource('../finance-preview/src/style.css');

const COLOURS: Record<string, string> = {
  bg: 'bg', surface: 'sf', 'surface-2': 'sf2', ink: 'ink', 'ink-2': 'ink2', 'ink-3': 'ink3', rule: 'rule', edge: 'edge',
  accent: 'acc', 'accent-ink': 'acc-ink', 'accent-soft': 'acc-soft', warn: 'warn', 'warn-soft': 'warn-soft', risk: 'bad',
  ok: 'ok', 'ok-soft': 'ok-soft',
};
const TYPE: Record<string, string> = { sans: 'ui', serif: 'display' };

/** The custom properties declared by the first rule whose selector list contains `selector` exactly. */
function tokens(css: string, selector: string): Map<string, string> {
  const rule = [...css.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)].find(([, sel]) => sel.split(',').map((s) => s.trim()).includes(selector));
  if (rule === undefined) throw new Error(`no rule for ${selector}`);
  return new Map([...rule[2].matchAll(/--([\w-]+):([^;]+)/g)].map(([, name, value]) => [name, value.trim().toUpperCase()]));
}

function expectMapped(view: Map<string, string>, console: Map<string, string>, names: Record<string, string>): void {
  for (const [app, own] of Object.entries(names)) expect([app, view.get(app)]).toEqual([app, console.get(own)]);
}

describe('graph-only view tokens', () => {
  it('in the dark theme are the Console’s dark tokens', () => {
    expectMapped(tokens(VIEW, ':root[data-view=graph][data-theme=dark]'), tokens(CONSOLE, ':root'), COLOURS);
  });

  it('in the light theme are the Console’s light tokens', () => {
    expectMapped(tokens(VIEW, ':root[data-view=graph][data-theme=light]'), tokens(CONSOLE, '[data-theme=light]'), COLOURS);
  });

  it('on the 3D stage, which stays dark in both themes, are the Console’s dark tokens', () => {
    expectMapped(tokens(VIEW, ':root[data-view=graph] .kg-stage'), tokens(CONSOLE, ':root'), COLOURS);
  });

  it('set the Console’s typefaces', () => {
    expectMapped(tokens(VIEW, ':root[data-view=graph]'), tokens(CONSOLE, ':root'), TYPE);
  });
});
