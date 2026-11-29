import { useState, type Ref } from 'react';
import { motion } from 'motion/react';
import { NotRecorded } from '@/components/Tags';
import { Button } from '@/components/ui/button';
import { fmt } from '@/lib/format';
import { durS, useReducedMotion } from '@/lib/motion';
import type { AskResponse, ChartSpec, Citation, RecordedAnswer, RecordedPart, TraceStep } from '@/lib/types';
import { AnswerChart } from './AnswerChart';
import { Citations } from './Citations';
import { Trace, WaitingRail } from './Trace';

const ROUTE_NAMES: Record<string, string> = {
  rag: '10-K passages',
  sql: 'Database (SQL)',
  anomaly: 'Anomaly scores',
  kg: 'Knowledge graph',
};
/** Plain words for every warning code the server sends (orchestrator/messages.py W_*). */
const WARNING_WORDS: Record<string, string> = {
  ROUTING_FALLBACK: 'the planning reply could not be read, so fixed rules chose the sources',
  NO_MATCHING_QUERY: 'no database query fits this question, so the database was not asked',
  PERIOD_NOT_COVERED: 'the synthetic ERP data does not cover the period named, so it was not used',
  DATES_IGNORED: 'dates outside the years named in the question were left out',
  TOO_MANY_COMPANIES: 'more companies are named than one answer covers, so only the first three named were used',
  OTHER_COMPANY_PASSAGES_DROPPED: '10-K passages about companies the question does not name were left out',
  SQL_NOT_RUN: 'a database query was refused, so its rows are missing',
  ANOMALY_NOT_RUN: 'an anomaly score lookup was refused, so its scores are missing',
  ANOMALY_TRUNCATED: 'the top anomaly scores read hold none in the period named, and more were not read',
  KG_NOT_READY: 'the knowledge graph is not built or its files do not match, so it gave no facts',
  UNKNOWN_COMPANY: 'a company the question names is not in the filings or the synthetic ERP data',
  OUT_OF_CORPUS_YEAR: 'the company filings do not cover a year the question names',
  PRUNED: 'sentences the evidence did not support were removed',
  UNVERIFIED: 'the check could not tie the answer to its evidence',
};
const OK_OUTCOMES = ['answered'];
const WARN_OUTCOMES = ['not_found', 'clarify'];

/** One answer, from a live reply or a recorded file, in the shape the card draws. */
export interface AnswerView {
  question: string;
  answer: string;
  outcome: string;
  route: string[];
  citations: Citation[];
  citedIds: string[];
  chart: ChartSpec | null;
  warnings: string[];
  latencyMs: number | null;
  trace: TraceStep[] | undefined;
  notRecorded: RecordedPart[];
  recorded: { commit: string | null; date: string | null; source: string } | null;
}

export function viewOfReply(question: string, r: AskResponse): AnswerView {
  return {
    question, answer: r.answer, outcome: r.outcome, route: r.route, citations: r.citations, citedIds: [],
    chart: r.chart, warnings: r.warnings, latencyMs: r.latency_ms, trace: r.trace, notRecorded: [], recorded: null,
  };
}

export function viewOfRecorded(a: RecordedAnswer): AnswerView {
  return {
    question: a.question, answer: a.answer, outcome: a.outcome, route: a.route, citations: a.citations,
    citedIds: a.cited_ids, chart: a.chart, warnings: a.warnings, latencyMs: a.latency_ms, trace: a.trace,
    notRecorded: a.not_recorded, recorded: { commit: a.commit, date: a.recorded_at, source: a.source },
  };
}

function badgeTone(outcome: string): string {
  if (OK_OUTCOMES.includes(outcome)) return 'ag-ok';
  return WARN_OUTCOMES.includes(outcome) ? 'ag-warn' : 'ag-risk';
}

function recordedLine(r: NonNullable<AnswerView['recorded']>): string {
  const at = r.commit === null ? 'Recorded at a commit not stated in the file' : `Recorded at ${r.commit}`;
  return r.date === null ? at : `${at} on ${fmt.date(r.date)}`;
}

function warningLine(code: string): string {
  return Object.hasOwn(WARNING_WORDS, code) ? `Warning: ${WARNING_WORDS[code]} (${code}).` : `Warning: ${code}`;
}

function Warnings({ warnings }: { warnings: string[] }) {
  if (warnings.length === 0) return <p className="note">No warnings</p>;
  return <>{warnings.map((w, i) => <p key={i} className="note">{warningLine(w)}</p>)}</>;
}

function Latency({ ms }: { ms: number | null }) {
  if (ms === null) return <p className="note">Latency: <NotRecorded /></p>;
  return <p className="note num">{`Answered in ${fmt.int(ms)} ms`}</p>;
}

export interface AnswerCardProps {
  view: AnswerView;
  /** The reply just arrived: fade the answer in, then the citations, and draw the trace. */
  animateIn?: boolean;
  /** Draw the trace left to right as it arrives (default: with animateIn); off when its steps were already shown live. */
  drawTrace?: boolean;
  titleRef?: Ref<HTMLHeadingElement>;
}

/** A recorded trace, complete at rest; "Replay the trace" draws it again from its recorded times, labelled as a replay. */
function RecordedTrace({ trace }: { trace: TraceStep[] }) {
  const reduced = useReducedMotion();
  const [replays, setReplays] = useState(0);
  return (
    <>
      <Trace key={replays} trace={trace} reveal={replays > 0 && !reduced} />
      <div className="chips">
        {replays > 0 && <span className="tag">Replay of a recorded run</span>}
        {!reduced && <Button variant="chip" onClick={() => setReplays((n) => n + 1)}>Replay the trace</Button>}
      </div>
    </>
  );
}

/** The card for one answer: question, outcome, route, trace, answer text, citations, chart, warnings, latency. */
export function AnswerCard({ view, animateIn = false, drawTrace = animateIn, titleRef }: AnswerCardProps) {
  const reduced = useReducedMotion();
  const fade = animateIn && !reduced;
  const { recorded } = view;
  return (
    <div>
      <h4 className="ag-title" tabIndex={-1} ref={titleRef}>{view.question}</h4>
      {recorded && view.trace && view.trace.length > 0
        ? <RecordedTrace trace={view.trace} />
        : <Trace trace={view.trace} reveal={drawTrace && !reduced} />}
      <motion.div
        initial={fade ? { opacity: 0 } : false}
        animate={{ opacity: 1 }}
        transition={{ duration: durS('base', reduced) }}
      >
        <div className="chips">
          <span className={`tag ag-badge ${badgeTone(view.outcome)}`}>{view.outcome.replaceAll('_', ' ')}</span>
          {view.route.map((r, i) => <span key={i} className="tag">{Object.hasOwn(ROUTE_NAMES, r) ? ROUTE_NAMES[r] : r}</span>)}
        </div>
        {recorded && <p className="note">{recordedLine(recorded)}</p>}
        {recorded && <p className="note">Read from {recorded.source}</p>}
        <p className="ag-ans">{view.answer}</p>
        <Warnings warnings={view.warnings} />
        <Latency ms={view.latencyMs} />
      </motion.div>
      <Citations
        citations={view.citations}
        citedIds={view.citedIds}
        missing={view.notRecorded.includes('citations')}
        fade={fade}
      />
      {view.chart && <AnswerChart spec={view.chart} />}
      {!view.chart && view.notRecorded.includes('chart') && <p className="note">Chart: <NotRecorded /></p>}
    </div>
  );
}

/** The card of a question still waiting for its reply. */
export function WaitingCard({ question, startedAt }: { question: string; startedAt: number }) {
  return (
    <div>
      <h4 className="ag-title" tabIndex={-1}>{question}</h4>
      <WaitingRail startedAt={startedAt} />
    </div>
  );
}
