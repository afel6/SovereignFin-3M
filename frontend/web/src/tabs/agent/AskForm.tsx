import { useEffect, useRef, type Ref } from 'react';
import { motion } from 'motion/react';
import { Button } from '@/components/ui/button';
import { useReducedMotion } from '@/lib/motion';

/** The questions of the recorded sample replies, offered as one-click starts. */
export const SAMPLE_QUESTIONS: string[] = [
  'What are the 5 biggest red flags in the payments of Alphabet Inc.?',
  'Show the top anomalies for Tesla',
  'Which vendors did Apple pay late in 2023?',
  "What were Apple's total net sales in 2023?",
];

const LANDING_HOLD_S = 0.3;
const LANDING_FADE_S = 1.2;
const LANDING_TOTAL_S = LANDING_HOLD_S + LANDING_FADE_S;

export interface AskFormProps {
  text: string;
  onText: (text: string) => void;
  onAsk: () => void;
  /** Fills the box whole and sends. */
  onChip: (question: string) => void;
  /** The message about the question, or an empty string. */
  note: string;
  inputRef: Ref<HTMLTextAreaElement>;
  /** Changes whenever a question lands in the box from elsewhere; 0 until then. Highlights the box. */
  landing: number;
}

/** Holds the soft accent highlight on the box for 300 ms, then fades it over 1.2 s. */
function Landing({ landing }: { landing: number }) {
  const reduced = useReducedMotion();
  if (landing === 0 || reduced) return null;
  return (
    <motion.span
      key={landing}
      aria-hidden="true"
      style={{ position: 'absolute', inset: 0, background: 'var(--accent-soft)', pointerEvents: 'none' }}
      initial={{ opacity: 1 }}
      animate={{ opacity: [1, 1, 0] }}
      transition={{ duration: LANDING_TOTAL_S, times: [0, LANDING_HOLD_S / LANDING_TOTAL_S, 1], ease: 'linear' }}
    />
  );
}

/** The question box, the Ask button and the suggested questions. */
export function AskForm({ text, onText, onAsk, onChip, note, inputRef, landing }: AskFormProps) {
  return (
    <>
      <form className="ag-live" onSubmit={(e) => { e.preventDefault(); onAsk(); }}>
        <label htmlFor="ag-q">Your question</label>
        <div style={{ position: 'relative', background: 'var(--surface)' }}>
          <Landing landing={landing} />
          <textarea
            id="ag-q"
            rows={4}
            ref={inputRef}
            value={text}
            onChange={(e) => onText(e.target.value)}
            style={{ position: 'relative', background: 'transparent' }}
          />
        </div>
        <Button variant="primary" type="submit">Ask</Button>
        <p className="note" id="ag-note" aria-live="polite">{note}</p>
      </form>
      <div className="ag-list">
        {SAMPLE_QUESTIONS.map((q) => (
          <Button key={q} variant="chip" className="ag-chip" onClick={() => onChip(q)}>{q}</Button>
        ))}
      </div>
    </>
  );
}

/** Runs `apply` with the question of each prefill whose counter is newer than the last one applied. */
export function usePrefill(prefill: { question: string; seq: number } | null, apply: (question: string) => void): void {
  const latest = useRef(apply);
  const applied = useRef(0);
  useEffect(() => { latest.current = apply; });
  const seq = prefill?.seq;
  const question = prefill?.question;
  useEffect(() => {
    if (seq === undefined || question === undefined || seq <= applied.current) return;
    applied.current = seq;
    latest.current(question);
  }, [seq, question]);
}
