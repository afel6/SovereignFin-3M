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
const WARNING_WORDS: Record<string, string> = {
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
