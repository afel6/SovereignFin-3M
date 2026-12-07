// The company drawer: one company's flags, late payments and vendors, with the agent one click away.
import { useEffect, useState, type ReactNode } from 'react';
import { motion } from 'motion/react';
import { useApp } from '@/app/context';
import { useShape } from '@/app/useShape';
import { MiniGraph, miniVendors } from '@/components/MiniGraph';
import { Mark, type MarkKind } from '@/components/Mark';
import { Sheet, SHEET_ENTER_MS } from '@/components/ui/sheet';
import { Button } from '@/components/ui/button';
import { kgProvenance } from '@/components/Panel';
import { SourceNote } from '@/components/SourceNote';
import { fmt } from '@/lib/format';
import { durS, staggerMs, useReducedMotion } from '@/lib/motion';
import { getCompany, type CompanyResult } from '@/lib/source';
import type { CompanyRow, CompanyShape, KgShape } from '@/lib/types';

const MS_PER_S = 1000;
const TOP_FLAGS = 5;
const LOAD_ERROR = 'This company could not be loaded.';

export interface CompanyDrawerProps {
  ticker: string | null;
  opener: HTMLElement | null;
  onClose: () => void;
}

function Section({ i, title, source, kind, children }: { i: number; title: string; source: string; kind?: MarkKind; children: ReactNode }) {
  const reduced = useReducedMotion();
  const delay = reduced ? 0 : (SHEET_ENTER_MS + staggerMs(i, 'items', false)) / MS_PER_S;
  return (
    <motion.section
      initial={reduced ? false : { opacity: 0 }}
      animate={{ opacity: 1 }}
      transition={{ duration: durS('base', reduced), delay }}
    >
      <h3>{title}</h3>
      {children}
      <p className="src">Source: {source}{kind && <Mark kind={kind} source={source} />}</p>
    </motion.section>
  );
}

function AtAGlance({ c, query }: { c: CompanyRow; query: string }) {
  return (
    <Section i={0} title="At a glance" source={query} kind="q">
      <dl className="dr-stats">
        <div><dt>Flagged invoices</dt><dd>{`${fmt.int(c.flagged_count)} of ${fmt.int(c.txn_count)}`}</dd></div>
        <div><dt>Flagged amount</dt><dd>{fmt.usdShort(c.flagged_amount)}</dd></div>
        <div><dt>Late payments</dt><dd className="late">{`${fmt.int(c.late_count)}, ${fmt.usdShort(c.late_amount)}`}</dd></div>
      </dl>
    </Section>
  );
}

function Body({ data, kg, kgOrigin, onAsk }: { data: CompanyShape; kg: KgShape | null; kgOrigin: 'live' | 'recorded'; onAsk: (name: string) => void }) {
  const c = data.company.rows[0];
  const name = c?.company_name ?? data.ticker;
  const vendors = kg ? miniVendors(kg, data.ticker) : [];
  return (
    <>
      <p><span className="tag">{data.ticker}</span>{c && <> <span className="tag">{c.sector}</span></>}</p>
      {c && <AtAGlance c={c} query={data.company.query} />}
      <Section i={1} title="Top flags" source={data.top_flags.query} kind="q">
        <ul className="dr-list">
          {data.top_flags.rows.slice(0, TOP_FLAGS).map((r) => (
            <li key={r.txn_id}>
              <span className="flag-ico" aria-hidden="true">⚑</span>
              <strong className="num">{fmt.usd(r.amount)}</strong>
              {` to ${r.vendor_name}, invoiced ${fmt.date(r.invoice_date)}, ${r.paid_on === null ? 'unpaid' : `paid ${fmt.date(r.paid_on)}`}: ${r.reasons.join('; ') || 'no rule reason'}`}
            </li>
          ))}
        </ul>
      </Section>
      <Section i={2} title="Late payments" source={data.late_payments.query} kind="q">
        {data.late_payments.rows.length === 0 ? <p className="note">No late payments recorded.</p> : (
          <ul className="dr-list">
            {data.late_payments.rows.map((r) => (
              <li key={r.vendor_id}>
                {`${r.vendor_name}: ${fmt.int(r.late_count)} late, ${r.avg_days_late.toFixed(1)} days late on average, ${fmt.usd(r.late_amount)}`}
              </li>
            ))}
          </ul>
        )}
      </Section>
      <Section i={3} title="Vendors" {...kgProvenance(kgOrigin)}>
        {vendors.length === 0 ? <p className="note">No vendor links recorded for this company.</p> : (
          <>
            <MiniGraph ticker={data.ticker} vendors={vendors} />
            <p className="note">A dashed amber line means the company pays this vendor late.</p>
          </>
        )}
      </Section>
      <AskAbout ticker={data.ticker} name={name} onAsk={onAsk} />
    </>
  );
}

/** In the graph-only view a link to the Console's Ask page about the company, in the top window; in the whole app,
 * the Agent tab with the question filled in. */
function AskAbout({ ticker, name, onAsk }: { ticker: string; name: string; onAsk: (name: string) => void }) {
  const { consoleAsk } = useApp();
  const label = `Ask the agent about ${name}`;
  if (consoleAsk !== null) return <a className="btn btn-primary" href={consoleAsk(ticker)} target="_top">{label}</a>;
  return <Button variant="primary" onClick={() => onAsk(name)}>{label}</Button>;
}

export function CompanyDrawer({ ticker, opener, onClose }: CompanyDrawerProps) {
  const { mode, askAgent } = useApp();
  const kg = useShape('kg');
  const [reply, setReply] = useState<{ ticker: string; result: CompanyResult } | null>(null);
  const [lastTicker, setLastTicker] = useState<string | null>(ticker);
  if (ticker !== null && ticker !== lastTicker) setLastTicker(ticker);

  useEffect(() => {
    if (ticker === null) return undefined;
    const controller = new AbortController();
    const origin = mode === 'live' ? 'live' : 'recorded';
    getCompany(ticker, mode, controller.signal).then(
      (result) => { if (!controller.signal.aborted) setReply({ ticker, result }); },
      () => { if (!controller.signal.aborted) setReply({ ticker, result: { data: null, origin, error: LOAD_ERROR } }); },
    );
    return () => controller.abort();
  }, [ticker, mode]);

  const shown = ticker ?? lastTicker;
  const result = reply !== null && reply.ticker === shown ? reply.result : null;
  const name = result?.data?.company.rows[0]?.company_name ?? shown ?? '';
  const ask = (n: string): void => { askAgent(`What are the red flags for ${n}?`); onClose(); };
  return (
    <Sheet
      open={ticker !== null}
      onOpenChange={(open) => { if (!open) onClose(); }}
      title={name}
      onCloseAutoFocus={(e) => { e.preventDefault(); opener?.focus(); }}
    >
      {result === null && <p className="note" role="status">Loading the company…</p>}
      {result !== null && result.data !== null && <SourceNote sourced={result} />}
      {result !== null && result.data === null && <p className="note" role="status">{result.error}</p>}
      {result !== null && result.data !== null && <Body data={result.data} kg={kg ? kg.data : null} kgOrigin={kg ? kg.origin : 'recorded'} onAsk={ask} />}
    </Sheet>
  );
}
