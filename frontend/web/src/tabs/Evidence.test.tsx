import { waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { claimText } from '@/lib/claims';
import { RECORDED, SNAPSHOT } from '@/lib/source';
import Evidence from '@/tabs/Evidence';
import { renderInApp } from '@/test/renderInApp';

vi.mock('@/components/EChart', () => ({
  EChart: (p: { ariaLabel: string }) => <div role="img" aria-label={p.ariaLabel} />,
}));

const claims = SNAPSHOT.results.claims;

async function renderEvidence(): Promise<HTMLElement> {
  const out = renderInApp(<Evidence />);
  await waitFor(() => expect(out.container.querySelectorAll('[data-claim]').length).toBeGreaterThan(0));
  return out.container;
}

describe('Evidence tab', () => {
  it('shows one element per claim with its claim text and no TODO', async () => {
    const c = await renderEvidence();
    await waitFor(() => expect(c.querySelectorAll('[data-claim]').length).toBe(claims.length));
    for (const claim of claims) {
      const els = c.querySelectorAll(`[data-claim="${CSS.escape(claim.name)}"]`);
      expect(els.length, claim.name).toBe(1);
      expect(els[0].textContent).toBe(claimText(claim));
      if (!claim.pending) expect(els[0].textContent).toBe(claim.expected);
    }
    expect(c.textContent).not.toContain('TODO');
  });
  it('lists every known limitation as plain text', async () => {
    const c = await renderEvidence();
    expect(RECORDED.limits.length).toBeGreaterThan(0);
    for (const l of RECORDED.limits) expect(c.textContent).toContain(l.title);
    expect(c.textContent).not.toContain('**');
    expect(c.querySelector('b, strong')).toBeNull();
  });
});
