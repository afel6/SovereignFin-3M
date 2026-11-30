import { useEffect, useState } from 'react';
import { motion } from 'motion/react';
import { durS, EASE, useReducedMotion } from '@/lib/motion';
import type { StreamStep } from '@/lib/stream';
import type { TraceStep, TraceStepName } from '@/lib/types';

const REVEAL_MS = 600;
const MIN_STEP_MS = 40;
const MIN_FADE_MS = 40;
const MIN_STEP_REM = 4.5;
const MIN_WEIGHT_MS = 25;
const TICK_MS = 100;
const PULSE_S = 1.6;
const PULSE_SPREAD = 0.12;
const PULSE_REST = 0.15;
const PULSE_PEAK = 0.7;
const MS_PER_S = 1000;
export const SLOT_STEPS: TraceStepName[] = ['plan', 'rag', 'sql', 'anomaly', 'kg', 'write', 'check', 'chart'];

const LINE = { position: 'absolute', top: -3, left: 0, right: 0, height: 3 } as const;

/** When each drawn step fills, in seconds: 600 ms shared by ms, at least 40 ms a step; the line stops after a failed step. */
export function revealPlan(trace: TraceStep[]): ({ delay: number; duration: number } | null)[] {
  const total = trace.reduce((sum, s) => sum + Math.max(0, s.ms), 0);
  let at = 0;
  let stopped = false;
  return trace.map((s) => {
    if (stopped || s.status === 'skipped') return null;
    const share = total > 0 ? Math.max(0, s.ms) / total : 1 / trace.length;
    const span = Math.max(MIN_STEP_MS, REVEAL_MS * share);
    const slot = { delay: at / MS_PER_S, duration: span / MS_PER_S };
    at += span;
    stopped = s.status === 'failed';
    return slot;
  });
}

function StepItem({ step, slot, reveal }: { step: TraceStep; slot: { delay: number; duration: number } | null; reveal: boolean }) {
  const hollow = step.status === 'skipped';
  const fill = step.status === 'failed' ? 'var(--risk)' : 'var(--accent)';
  return (
    <li
      data-step={step.step}
      data-status={step.status}
      style={{
        position: 'relative',
        flexGrow: Math.max(step.ms, MIN_WEIGHT_MS),
        flexBasis: 0,
        minWidth: `${MIN_STEP_REM}rem`,
        borderTopColor: hollow ? 'var(--ink-3)' : 'var(--rule)',
        borderTopStyle: hollow ? 'dashed' : 'solid',
      }}
    >
      {slot && (
        <motion.span
          aria-hidden="true"
          style={{ ...LINE, background: fill, transformOrigin: 'left' }}
          initial={reveal ? { scaleX: 0 } : false}
          animate={{ scaleX: 1 }}
          transition={{ duration: slot.duration, delay: slot.delay, ease: 'linear' }}
        />
      )}
      <span>{step.step}</span>
      <br />
      <motion.span
        className="num"
        initial={reveal ? { opacity: 0 } : false}
        animate={{ opacity: 1 }}
        transition={{ duration: MIN_FADE_MS / MS_PER_S, delay: slot?.delay ?? 0 }}
      >
        {step.status === 'failed' ? 'failed, ' : step.status === 'skipped' ? 'skipped, ' : ''}{`${step.ms} ms`}
      </motion.span>
    </li>
  );
}

/** The steps the agent took as a timeline; `reveal` draws it left to right once, as the reply arrives. */
export function Trace({ trace, reveal }: { trace: TraceStep[] | undefined; reveal: boolean }) {
  const reduced = useReducedMotion();
  if (!trace || trace.length === 0) return <p className="note">No step trace was recorded for this answer.</p>;
  const plan = revealPlan(trace);
  return (
    <ol className="ag-steps" aria-label="Steps the agent took" tabIndex={0}>
      {trace.map((s, i) => <StepItem key={i} step={s} slot={plan[i] ?? null} reveal={reveal && !reduced} />)}
    </ol>
  );
}

function pulseTimes(i: number): number[] {
  const c = (i + 0.5) / SLOT_STEPS.length;
  return [0, Math.max(0.001, c - PULSE_SPREAD), c, Math.min(0.999, c + PULSE_SPREAD), 1];
}

/** Seconds since `startedAt` with one decimal, ticking every 100 ms. */
function useElapsed(startedAt: number): string {
  const [now, setNow] = useState(() => performance.now());
  useEffect(() => {
    const id = setInterval(() => setNow(performance.now()), TICK_MS);
    return () => clearInterval(id);
  }, []);
  return Math.max(0, (now - startedAt) / MS_PER_S).toFixed(1);
}

function Elapsed({ startedAt }: { startedAt: number }) {
  return <p className="note num">Waiting for the agent: {useElapsed(startedAt)} s</p>;
}

/** The words under a streamed step: "running" while it runs, then its status and real ms, as the trace shows them.
 * A step still running when the run ended (an error, or a newer question) is "not finished". */
function streamLabel(s: StreamStep, ended = false): string {
  if (s.status === 'running') return ended ? 'not finished' : 'running';
  const ms = s.ms === undefined ? '' : `${s.ms} ms`;
  if (s.status === 'ok') return ms;
  return ms === '' ? s.status : `${s.status}, ${ms}`;
}

function StreamItem({ s, reduced, ended }: { s: StreamStep; reduced: boolean; ended: boolean }) {
  // Once the run has ended, a step left running pulses no more: it shows no progress it does not have.
  const runningNow = s.status === 'running' && !ended;
  const hollow = s.status === 'running' || s.status === 'skipped';
  return (
    <li
      data-step={s.step}
      data-status={s.status}
      style={{
        position: 'relative', flexGrow: Math.max(s.ms ?? 0, MIN_WEIGHT_MS), flexBasis: 0, minWidth: `${MIN_STEP_REM}rem`,
        borderTopColor: hollow ? 'var(--ink-3)' : 'var(--rule)', borderTopStyle: hollow ? 'dashed' : 'solid',
      }}
    >
      {runningNow && !reduced && (
        <motion.span
          aria-hidden="true" style={{ ...LINE, background: 'var(--accent)' }}
          animate={{ opacity: [PULSE_REST, PULSE_PEAK, PULSE_REST] }}
          transition={{ duration: PULSE_S, repeat: Infinity, ease: 'linear' }}
        />
      )}
      {!hollow && (
        <motion.span
          aria-hidden="true"
          style={{ ...LINE, background: s.status === 'failed' ? 'var(--risk)' : 'var(--accent)', transformOrigin: 'left' }}
          initial={reduced ? false : { scaleX: 0 }} animate={{ scaleX: 1 }}
          transition={{ duration: durS('fast', reduced), ease: EASE.out }}
        />
      )}
      <span>{s.step}</span>
      <br />
      <span className="num">{streamLabel(s, ended)}</span>
    </li>
  );
}

/** Live stream: only the steps the server has sent, in the order they first arrived, each lit as its event lands.
 * `startedAt` null means the run has ended (an error or a stop), so nothing on the rail still runs. */
export function StreamRail({ steps, startedAt }: { steps: StreamStep[]; startedAt: number | null }) {
  const reduced = useReducedMotion();
  const ended = startedAt === null;
  return (
    <div>
      <ol className="ag-steps" aria-label="Steps the agent has taken so far" tabIndex={0}>
        {steps.map((s) => <StreamItem key={s.step} s={s} reduced={reduced} ended={ended} />)}
      </ol>
      {startedAt !== null && <Elapsed startedAt={startedAt} />}
    </div>
  );
}

/** Eight hollow step slots with one soft accent pulse along the rail (still under reduced motion); no step is marked
 * running, because POST /ask replies whole. */
export function WaitingRail({ startedAt }: { startedAt: number }) {
  const reduced = useReducedMotion();
  const seconds = useElapsed(startedAt);
  return (
    <div>
      <ol className="ag-steps" aria-label="Steps the agent will take, waiting for its reply">
        {SLOT_STEPS.map((name, i) => (
          <li key={name} data-slot={name} style={{ position: 'relative', borderTopColor: 'var(--rule)', borderTopStyle: 'dashed' }}>
            {!reduced && (
              <motion.span
                aria-hidden="true"
                style={{ ...LINE, background: 'var(--accent)' }}
                animate={{ opacity: [PULSE_REST, PULSE_REST, PULSE_PEAK, PULSE_REST, PULSE_REST] }}
                transition={{ duration: PULSE_S, times: pulseTimes(i), repeat: Infinity, ease: 'linear' }}
              />
            )}
            {name}
          </li>
        ))}
      </ol>
      <p className="note num">Waiting for the agent: {seconds} s</p>
    </div>
  );
}
