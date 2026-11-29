// Number and date formats used across the page (en-US, UTC dates, tabular figures set in CSS).

const SCORE_DECIMALS = 4;
/** The largest score shown below 1: a rank score under 1 never reads as 1.0000. */
const SCORE_CEILING = 0.9999;
const BILLION = 1e9;
const MILLION = 1e6;
const THOUSAND = 1e3;

export interface ShortUsd { value: number; digits: number; suffix: string }

/** The parts of fmt.usdShort: a scaled value, its decimal digits and the B, M or K suffix. */
export function shortUsdParts(n: number): ShortUsd {
  if (n >= BILLION) return { value: n / BILLION, digits: 2, suffix: 'B' };
  if (n >= MILLION) return { value: n / MILLION, digits: 1, suffix: 'M' };
  if (n >= THOUSAND) return { value: n / THOUSAND, digits: 1, suffix: 'K' };
  return { value: n, digits: 0, suffix: '' };
}

export const fmt = {
  int: (n: number): string => n.toLocaleString('en-US', { maximumFractionDigits: 0 }),
  usd: (n: number): string =>
    `$${n.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`,
  usdShort: (n: number): string => {
    const { value, digits, suffix } = shortUsdParts(n);
    return `$${value.toFixed(digits)}${suffix}`;
  },
  /** A count and its noun, singular for exactly 1: count(1, 'fact') is "1 fact", count(1200, 'fact') "1,200 facts". */
  count: (n: number, one: string, many = `${one}s`): string => `${fmt.int(n)} ${fmt.word(n, one, many)}`,
  /** The word that goes with a count, `one` for exactly 1: word(1, 'is', 'are') is "is", word(3, 'second') "seconds". */
  word: (n: number, one: string, many = `${one}s`): string => (n === 1 ? one : many),
  pct: (x: number, digits = 1): string => `${(x * 100).toFixed(digits)}%`,
  /** Four decimals; a score below 1 is never shown as 1.0000. */
  score: (x: number): string => (x < 1 ? Math.min(x, SCORE_CEILING) : x).toFixed(SCORE_DECIMALS),
  /** "2022-03" or "2022-03-01" -> "Mar 2022". */
  month: (m: string): string =>
    new Date(`${m.slice(0, 7)}-01T00:00:00Z`).toLocaleString('en-US', { month: 'short', year: 'numeric', timeZone: 'UTC' }),
  /** "2022-03-05" -> "Mar 5, 2022"; null -> "unpaid". */
  date: (d: string | null): string =>
    d === null
      ? 'unpaid'
      : new Date(`${d}T00:00:00Z`).toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric', timeZone: 'UTC' }),
};

/** Every "YYYY-MM" month from the first to the last date's month, inclusive. */
export function monthsBetween(first: string, last: string): string[] {
  const out: string[] = [];
  let y = Number(first.slice(0, 4));
  let m = Number(first.slice(5, 7));
  const endKey = last.slice(0, 7);
  for (;;) {
    const key = `${y}-${String(m).padStart(2, '0')}`;
    out.push(key);
    if (key >= endKey) return out;
    m += 1;
    if (m > 12) { m = 1; y += 1; }
  }
}
