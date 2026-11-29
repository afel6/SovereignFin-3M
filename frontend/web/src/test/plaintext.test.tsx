// Server and recorded text is shown literally: no markup, Markdown or link is made from it.
import { fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { RECORDED } from '@/lib/source';
import type { AskResponse, KgShape } from '@/lib/types';
import { installFakeFetch } from './fakeFetch';
import { renderInApp } from './renderInApp';

vi.mock('@/components/EChart', () => ({
  EChart: (p: { ariaLabel: string }) => <div role="img" aria-label={p.ariaLabel} />,
}));
vi.mock('@/lib/webgl', () => ({ hasWebGL: () => false }));

const EVIL = '<b>Evil</b> **v**';
const kgFixture: KgShape = {
  nodes: [
    { id: 'c0', label: 'Acme', type: 'company' },
    { id: 'v0', label: EVIL, type: 'vendor' },
  ],
  edges: [{ source: 'c0', target: 'v0', relation: 'supplied_by', source_ref: 'erp:1' }],
};
vi.mock('@/app/useShape', async () => {
  const { companyNames } = await import('@/lib/companies');
  return {
    useShape: (name: string) => (name === 'kg' ? { data: kgFixture, origin: 'recorded', error: null } : null),
    useCompanyNames: () => companyNames(kgFixture),
  };
});

const FORBIDDEN = 'b, strong, em, i, a[href], img, script';

const ANSWER = '<b>bold</b> **x** [link](http://evil.example/x)\nsecond line';
const STEPS = ['plan', 'rag', 'sql', 'anomaly', 'kg', 'write', 'check', 'chart'] as const;
const reply: AskResponse = {
  answer: ANSWER,
  outcome: 'answered',
  citations: [{ id: '<i>c1</i>', source: 'rag', ticker: null, text: '**t** <script>alert(1)</script>' }],
  chart: {
    chart_type: 'table', title: '<b>T</b>', x_field: 'k', y_fields: ['v'],
    data: [{ k: '<img src=x onerror=alert(1)>', v: 1 }],
  },
  route: ['rag'], latency_ms: 12, mode: 'cloud', warnings: ['<b>W</b>'],
  trace: STEPS.map((step) => ({ step, ms: 1, status: 'ok' as const })),
};

describe('plain text only', () => {
  it('live agent reply shows every server string literally, streamed steps included', async () => {
    const fake = installFakeFetch();
    const { default: Agent } = await import('@/tabs/Agent');
    const { container } = renderInApp(<Agent />, { mode: 'live' });
    await userEvent.type(screen.getByRole('textbox', { name: 'Your question' }), 'q?');
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }));
    const call = await fake.call(0);
    expect(call.url).toBe('/ask/stream');
    const body = call.respondStream(200);
    const step = '<b>plan</b>';
    body.send(`event: step
data: ${JSON.stringify({ step, status: '<i>running</i>' })}

`);
    await waitFor(() => expect(container.textContent).toContain(step));
    expect(container.textContent).toContain('<i>running</i>');
    expect(container.querySelector(FORBIDDEN)).toBeNull();
    body.send(`event: answer
data: ${JSON.stringify(reply)}

`);
    await waitFor(() => expect(container.querySelector('p.ag-ans')).not.toBeNull());
    expect(container.querySelector('p.ag-ans')?.textContent).toBe(ANSWER);
    const literal = [reply.citations[0].id, reply.citations[0].text, '<b>W</b>', '<b>T</b>', '<img src=x onerror=alert(1)>'];
    for (const t of literal) expect(container.textContent).toContain(t);
    expect(container.querySelector(FORBIDDEN)).toBeNull();
  });

  it('recorded answer text is the recorded string', async () => {
    const rec = RECORDED.answers.find((a) => a.answer.length > 0)!;
    const { default: Agent } = await import('@/tabs/Agent');
    const { container } = renderInApp(<Agent />, { mode: 'recorded', agentPrefill: { question: rec.question, seq: 1 } });
    await waitFor(() => expect(container.querySelector('p.ag-ans')).not.toBeNull());
    expect(container.querySelector('p.ag-ans')?.textContent).toBe(rec.answer);
    expect(container.querySelector(FORBIDDEN)).toBeNull();
  });

  it('knowledge graph facts panel shows a markup-like label literally', async () => {
    const { default: Graph } = await import('@/tabs/Graph');
    const { container } = renderInApp(<Graph active />);
    fireEvent.change(await screen.findByLabelText('Find a node'), { target: { value: 'Evil' } });
    fireEvent.click(await screen.findByText(EVIL));
    await waitFor(() => expect(screen.getAllByText(EVIL, { exact: false }).length).toBeGreaterThan(0));
    expect(container.textContent).toContain(EVIL);
    expect(container.querySelector('b')).toBeNull();
  });
});
