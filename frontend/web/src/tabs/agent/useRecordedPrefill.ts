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

/** Looks up each new prefill among the recorded answers: `onHit` gets the saved answer, `onMiss` the nearby ones. */
export function useRecordedPrefill(onHit: (hit: RecordedAnswer) => void, onMiss: (missing: Missing) => void): void {
  const { agentPrefill } = useApp();
  const names = useCompanyNames();
  usePrefill(agentPrefill, (q) => {
    const hit = RECORDED.answers.find((a) => sameQuestion(a.question, q));
    if (hit) {
      onHit(hit);
      return;
    }
    const companies = companiesIn(q, names);
    onMiss({ question: q, ids: new Set(RECORDED.answers.filter((a) => mentions(a, companies)).map((a) => a.id)) });
  });
}
