import { useMemo, useState } from 'react';
import { useApp } from '@/app/context';
import { useCompanyNames } from '@/app/useShape';
import { RECORDED } from '@/lib/source';
import type { RecordedAnswer } from '@/lib/types';
import { usePrefill } from './AskForm';

export interface Missing { question: string; ids: Set<string> }

const COMPANY_SUFFIX = /,?\s+(inc\.?|corp\.?|corporation|company|co\.?|ltd\.?|plc|holdings)$/i;

function escapeRegex(s: string): string {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}

/** The companies the question names (by ticker as a word, or by name without its suffix): ticker -> short lower-case name. */
export function companiesIn(question: string, names: Map<string, string>): Map<string, string> {
  const lower = question.toLowerCase();
  const found = new Map<string, string>();
  for (const [ticker, name] of names) {
    const short = name.replace(COMPANY_SUFFIX, '').toLowerCase();
    const byName = short !== '' && lower.includes(short);
    const byTicker = new RegExp(`(^|[^A-Za-z0-9])${escapeRegex(ticker)}([^A-Za-z0-9]|$)`).test(question);
    if (byName || byTicker) found.set(ticker, short || name.toLowerCase());
  }
  return found;
}

function mentions(a: RecordedAnswer, companies: Map<string, string>): boolean {
  const q = a.question.toLowerCase();
  return [...companies].some(([ticker, short]) => a.ticker === ticker || q.includes(short));
}

function sameQuestion(a: string, b: string): boolean {
  return a.trim().toLowerCase() === b.trim().toLowerCase();
}

/** The question with no recorded answer and the recorded answers about the companies it names. */
function nearby(question: string, names: Map<string, string>): Missing {
  const companies = companiesIn(question, names);
  return { question, ids: new Set(RECORDED.answers.filter((a) => mentions(a, companies)).map((a) => a.id)) };
}

/** Looks up each new prefill among the recorded answers: `onHit` gets the saved answer; a question with none becomes
 * `missing`, with the nearby answers worked out from the company names on every render, so a prefill that comes before
 * the names have loaded still finds them. `clearMissing` goes back to the full list. */
export function useRecordedPrefill(onHit: (hit: RecordedAnswer) => void): { missing: Missing | null; clearMissing: () => void } {
  const { agentPrefill } = useApp();
  const names = useCompanyNames();
  const [missed, setMissed] = useState<string | null>(null);
  usePrefill(agentPrefill, (q) => {
    const hit = RECORDED.answers.find((a) => sameQuestion(a.question, q));
    setMissed(hit ? null : q);
    if (hit) onHit(hit);
  });
  const missing = useMemo(() => (missed === null ? null : nearby(missed, names)), [missed, names]);
  return { missing, clearMissing: () => setMissed(null) };
}
