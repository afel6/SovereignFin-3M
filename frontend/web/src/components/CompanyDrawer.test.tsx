import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { CompanyDrawer } from '@/components/CompanyDrawer';
import { SNAPSHOT } from '@/lib/source';
import { renderInApp } from '@/test/renderInApp';
import { installFakeFetch, type FakeFetch } from '@/test/fakeFetch';

const shapeOrigin = vi.hoisted(() => ({ value: 'live' as 'live' | 'recorded' }));

vi.mock('@/app/useShape', async () => {
  const { SNAPSHOT: snap } = await import('@/lib/source');
  const { companyNames } = await import('@/lib/companies');
  const names = companyNames(snap.kg);
  return { useShape: () => ({ data: snap.kg, origin: shapeOrigin.value, error: null }), useCompanyNames: () => names };
});

const APPLE = SNAPSHOT.companies.AAPL.company.rows[0].company_name;
const MICROSOFT = SNAPSHOT.companies.MSFT.company.rows[0].company_name;

async function callFor(ff: FakeFetch, ticker: string) {
  await waitFor(() => expect(ff.calls.some((c) => c.url.includes(`/company/${ticker}`))).toBe(true));
  return ff.calls.find((c) => c.url.includes(`/company/${ticker}`))!;
}

const settle = () => act(async () => { await new Promise<void>((r) => setTimeout(r, 0)); });

describe('CompanyDrawer', () => {
  it('keeps the newer ticker when the older reply arrives last', async () => {
    const ff = installFakeFetch();
    const onClose = vi.fn();
    const { rerender } = renderInApp(<CompanyDrawer ticker="AAPL" opener={null} onClose={onClose} />, { mode: 'live' });
    const apple = await callFor(ff, 'AAPL');
    const appleReply = apple.respond(200);
    rerender(<CompanyDrawer ticker="MSFT" opener={null} onClose={onClose} />);
    const msft = await callFor(ff, 'MSFT');
    msft.respond(200).body(SNAPSHOT.companies.MSFT);
    expect((await screen.findAllByText(MICROSOFT)).length).toBeGreaterThan(0);
    appleReply.body(SNAPSHOT.companies.AAPL);
    await settle();
    expect(screen.getAllByText(MICROSOFT).length).toBeGreaterThan(0);
    expect(screen.queryByText(APPLE)).not.toBeInTheDocument();
  });

  it('answers from the snapshot in recorded mode and asks the agent about the company', async () => {
    const askAgent = vi.fn();
    renderInApp(<CompanyDrawer ticker="AAPL" opener={null} onClose={vi.fn()} />, { askAgent });
    expect((await screen.findAllByText(APPLE)).length).toBeGreaterThan(0);
    await userEvent.click(screen.getByRole('button', { name: `Ask the agent about ${APPLE}` }));
    expect(askAgent).toHaveBeenCalledWith(`What are the red flags for ${APPLE}?`);
  });

  it('marks the Vendors section as read from the committed snapshot in recorded mode', async () => {
    shapeOrigin.value = 'recorded';
    try {
      renderInApp(<CompanyDrawer ticker="AAPL" opener={null} onClose={vi.fn()} />);
      const source = 'frontend/web/src/data/snapshot.json (kg), exported from the knowledge-graph triples';
      expect(await screen.findByRole('button', { name: `Read from a committed results file: ${source}` })).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /Knowledge graph facts of AAPL/ })).toBeNull();
    } finally {
      shapeOrigin.value = 'live';
    }
  });

  it('closes on Escape and returns focus to the opener', async () => {
    const onClose = vi.fn();
    function Host() {
      const [ticker, setTicker] = useState<string | null>(null);
      const [opener, setOpener] = useState<HTMLElement | null>(null);
      return (
        <>
          <button type="button" onClick={(e) => { setOpener(e.currentTarget); setTicker('AAPL'); }}>Open Apple</button>
          <CompanyDrawer ticker={ticker} opener={opener} onClose={() => { onClose(); setTicker(null); }} />
        </>
      );
    }
    renderInApp(<Host />);
    const opener = screen.getByRole('button', { name: 'Open Apple' });
    await userEvent.click(opener);
    await screen.findByRole('dialog');
    await userEvent.keyboard('{Escape}');
    expect(onClose).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(opener).toHaveFocus());
  });
});
