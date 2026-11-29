import { waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { claimText, PENDING_TEXT } from '@/lib/claims';
import { SNAPSHOT } from '@/lib/source';
import Data from '@/tabs/Data';
import { renderInApp } from '@/test/renderInApp';

vi.mock('@/components/EChart', () => ({
  EChart: (p: { ariaLabel: string }) => <div role="img" aria-label={p.ariaLabel} />,
}));

const claims = SNAPSHOT.results.claims;
const SHOWN = [
  'rdl.test.gbdt.auprc', 'rdl.test.gnn.auprc', 'rdl.test.rules.auprc',
  'core.10k.system.numeric_match', 'core.10k.baseline.numeric_match',
];

async function renderData(): Promise<HTMLElement> {
  const out = renderInApp(<Data />);
  await waitFor(() => expect(out.container.querySelectorAll('section.panel').length).toBeGreaterThan(0));
  await waitFor(() => expect(out.container.querySelectorAll('[data-claim]').length).toBeGreaterThan(0));
  return out.container;
}

describe('Data tab claims', () => {
  it('every claim element shows exactly the claim text, and non-pending ones the expected value', async () => {
    const c = await renderData();
    for (const el of Array.from(c.querySelectorAll('[data-claim]'))) {
      const claim = claims.find((x) => x.name === el.getAttribute('data-claim'));
      expect(claim, el.getAttribute('data-claim') ?? '').toBeDefined();
      expect(el.textContent).toBe(claimText(claim));
      if (claim?.pending === false) expect(el.textContent).toBe(claim.expected);
      if (claim?.pending) expect(el.textContent).toBe(PENDING_TEXT);
    }
  });
  it('shows the headline claims', async () => {
    const c = await renderData();
    const names = new Set(Array.from(c.querySelectorAll('[data-claim]')).map((e) => e.getAttribute('data-claim')));
    for (const n of SHOWN) expect(names.has(n), n).toBe(true);
  });
  it('never shows TODO and every panel names its source', async () => {
    const c = await renderData();
    expect(c.textContent).not.toContain('TODO');
    const panels = Array.from(c.querySelectorAll('section.panel'));
    expect(panels.length).toBeGreaterThan(0);
    for (const p of panels) expect(p.textContent).toContain('Source:');
  });
});
