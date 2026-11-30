import { Panel } from '@/components/Panel';
import { findClaim } from '@/lib/claims';
import type { Claim, ResultsShape } from '@/lib/types';
import { ClaimView } from './ClaimValue';

type Tone = 'bar' | 'base' | 'text';
interface QaRow { label: string; claim: string; tone: Tone; unit?: string }
const row = (label: string, claim: string, tone: Tone = 'bar', unit?: string): QaRow => ({ label, claim, tone, unit });

export const QA_GROUPS: { title: string; rows: QaRow[] }[] = [
  { title: 'Questions on 10-K filings', rows: [
    row('Numbers matched, our system', 'core.10k.system.numeric_match'),
    row('Numbers matched, plain RAG', 'core.10k.baseline.numeric_match', 'base'),
    row('Citation correct, our system', 'core.10k.system.citation_correct'),
    row('Citation correct, plain RAG', 'core.10k.baseline.citation_correct', 'base'),
  ] },
  { title: 'Knowledge graph on or off', rows: [
    row('Evidence found, graph on', 'kg.retrieval.kg_on.evidence_hit'),
    row('Evidence found, graph off', 'kg.retrieval.kg_off.evidence_hit', 'base'),
    row('Answer correct, graph on', 'kg.live.kg_on.answer_hit'),
    row('Answer correct, graph off', 'kg.live.kg_off.answer_hit', 'base'),
  ] },
  { title: 'Passage retrieval, recall at 5', rows: [
    row('With filter', 'retrieval.test.filter_on.recall_at_5'),
    row('Without filter', 'retrieval.test.filter_off.recall_at_5', 'base'),
    row('Best possible filter', 'retrieval.test.oracle.recall_at_5', 'base'),
  ] },
  { title: 'Speed and other checks', rows: [
    row('Median time, our system', 'core.10k.system.p50_ms', 'text', ' ms'),
    row('Median time, plain RAG', 'core.10k.baseline.p50_ms', 'text', ' ms'),
    row('SQL answers cited correctly', 'core.sql.system.citation_correct', 'text'),
    row('Anomaly answers cited correctly', 'core.anomaly.system.citation_correct', 'text'),
  ] },
];

/** A value between 0 and 1 from "0.925" or "74/80"; null for anything else, and for a pending claim. */
export function ratioOf(claim: Claim | undefined): number | null {
  if (!claim || claim.pending || claim.expected.trim() === '') return null;
  const [a, b] = claim.expected.split('/');
  const r = b === undefined ? Number(a) : Number(a) / Number(b);
  return Number.isFinite(r) ? Math.min(1, Math.max(0, r)) : null;
}

function QaLine({ r, results }: { r: QaRow; results: ResultsShape }) {
  const claim = findClaim(results, r.claim);
  const ratio = r.tone === 'text' ? null : ratioOf(claim);
  const unit = r.unit && claim && !claim.pending ? r.unit : '';
  return (
    <div className={ratio === null ? 'd-row d-nobar' : 'd-row'}>
      <span>{r.label}</span>
      {ratio !== null && (
        <span className="d-trk"><i className={r.tone === 'base' ? 'base' : undefined} style={{ width: `${ratio * 100}%` }} /></span>
      )}
      <span className="num"><ClaimView claim={claim} name={r.claim} />{unit}</span>
    </div>
  );
}

export function QaPanel({ results }: { results: ResultsShape }) {
  const pending = results.claims.filter((c) => c.pending).length;
  return (
    <Panel
      title="Question answering benchmark" kind="v" className="span-6"
      source="python verify.py, claims from evaluation/core, evaluation/kg and evaluation/retrieval"
    >
      <p className="note">Bars run from 0 to 1. Blue is the system or the feature switched on; grey is the comparison.</p>
      {QA_GROUPS.map((g) => (
        <div key={g.title}>
          <h4 className="d-grp">{g.title}</h4>
          {g.rows.map((r) => <QaLine key={r.claim} r={r} results={results} />)}
        </div>
      ))}
      {pending > 0 && <p className="note">{pending} more claims are pending the final run; the Evidence tab lists them.</p>}
    </Panel>
  );
}
