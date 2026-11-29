import { waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { claimText } from '@/lib/claims';
import { RECORDED, SNAPSHOT } from '@/lib/source';
import Evidence from '@/tabs/Evidence';
import { EntranceScope } from '@/lib/motion';
import { holdMotionClock } from '@/test/motionClock';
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

describe('Evidence pipeline drawing, once per tab per session', () => {
  // Parts not yet drawn: a box or arrowhead still faded out, or a connector not yet drawn along its length.
  const undrawn = (c: HTMLElement) => c.querySelectorAll('svg.ev-flow [style*="opacity: 0"], svg.ev-flow line[stroke-dashoffset="1px"]');

  const flow = (c: HTMLElement) => waitFor(() => expect(c.querySelector('svg.ev-flow')).not.toBeNull());

  it('draws the pipeline step by step on the first visit and complete at once on a return', async () => {
    holdMotionClock();
    const first = renderInApp(<EntranceScope name="evidence-visits"><Evidence /></EntranceScope>);
    await flow(first.container);
    expect(undrawn(first.container).length).toBeGreaterThan(0);
    first.unmount();
    const back = renderInApp(<EntranceScope name="evidence-visits"><Evidence /></EntranceScope>);
    await flow(back.container);
    expect(undrawn(back.container)).toHaveLength(0);
  });
});
