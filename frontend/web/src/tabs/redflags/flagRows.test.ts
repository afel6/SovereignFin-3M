import { describe, expect, it } from 'vitest';
import { SNAPSHOT } from '@/lib/source';
import type { RedflagsShape } from '@/lib/types';
import { companyFlagged, countParts, kindTotal, listing, sortPhrase, tieNote, type CountInput, type KindFilter, type Sort } from './flagRows';

const RED = SNAPSHOT.redflags;
const BY_SCORE: Sort = { key: 'score', dir: -1 };
const line = (c: CountInput, n = c.shown): string => {
  const p = countParts(c);
  return `${p.before}${n}${p.after}`;
};

function input(red: RedflagsShape, filter: KindFilter, shown: number, over: Partial<CountInput> = {}): CountInput {
  return {
    listing: listing(red, filter), filter, shown, listed: red.top_flags.rows.length,
    allTotal: red.top_flags.rows[0].total_rows, ofKind: kindTotal(red, filter), company: null, sort: BY_SCORE, ...over,
  };
}

describe('sortPhrase', () => {
  it.each([
    [{ key: 'score', dir: -1 }, 'highest score first'],
    [{ key: 'score', dir: 1 }, 'lowest score first'],
    [{ key: 'amount', dir: -1 }, 'highest amount first'],
    [{ key: 'invoice_date', dir: -1 }, 'latest invoice date first'],
    [{ key: 'paid_on', dir: 1 }, 'earliest paid date first'],
  ] as [Sort, string][])('words %j as "%s"', (sort, phrase) => {
    expect(sortPhrase(sort)).toBe(phrase);
  });
});

describe('countParts', () => {
  it('says "highest score first" only while the rows are sorted by score, highest first', () => {
    const total = RED.top_flags.rows[0].total_rows.toLocaleString('en-US');
    expect(line(input(RED, null, 100))).toBe(`Showing 100 of ${total} flagged invoices, highest score first`);
    expect(line(input(RED, null, 100, { sort: { key: 'amount', dir: -1 } }))).toBe(`Showing 100 of ${total} flagged invoices, highest amount first`);
    expect(line(input(RED, null, 100, { sort: { key: 'amount', dir: -1 } }))).not.toContain('score');
  });

  it("counts one company's rows against that company's flagged invoices, and says whose they are", () => {
    const ticker = RED.top_flags.rows[0].ticker;
    const total = companyFlagged(RED, ticker)!;
    const shown = RED.top_flags.rows.filter((r) => r.ticker === ticker).length;
    expect(total).toBe(RED.heatmap.rows.filter((r) => r.ticker === ticker).reduce((n, r) => n + r.flagged_count, 0));
    const c = input(RED, null, shown, { company: { ticker, total }, sort: { key: 'paid_on', dir: -1 } });
    expect(line(c)).toBe(`Showing ${shown} of ${total.toLocaleString('en-US')} flagged invoices of ${ticker}, latest paid date first`);
  });

  it('gives no company total when the heatmap has no row for the company', () => {
    expect(companyFlagged(RED, 'NO-SUCH')).toBeNull();
    const c = input(RED, null, 0, { company: { ticker: 'NO-SUCH', total: null } });
    expect(line(c)).toBe('Showing 0 listed flags of NO-SUCH, highest score first');
    expect(line(c)).not.toMatch(/of 0 /);
  });

  it('words one listed flag of a company with no total in the singular', () => {
    const c = input(RED, null, 1, { company: { ticker: 'NO-SUCH', total: null } });
    expect(line(c)).toBe('Showing 1 listed flag of NO-SUCH, highest score first');
  });

  it('words one listed flag of a kind and a company in the singular', () => {
    const filter = { kind: 'split_payment' };
    const c = input(RED, filter, 1, { company: { ticker: 'AAPL', total: 40 } });
    expect(line(c)).toBe(`1 of the ${listing(RED, filter).rows.length} listed flags of this kind is of AAPL, highest score first`);
  });

  it('with a reason and a company, counts among the listed flags of that kind only: no total of one company and one kind is known', () => {
    const filter = { kind: 'split_payment' };
    const c = input(RED, filter, 2, { company: { ticker: 'AAPL', total: 40 } });
    expect(line(c)).toBe(`2 of the ${listing(RED, filter).rows.length} listed flags of this kind are of AAPL, highest score first`);
    expect(line(c)).not.toContain('out of');
  });

  it('stops at "... listed flags are of this kind" for a kind neither a panel nor the reasons panel lists', () => {
    const filter = { kind: 'A reason text no rule names' };
    const red: RedflagsShape = {
      ...RED,
      top_flags: { ...RED.top_flags, rows: [{ ...RED.top_flags.rows[0], reason_kinds: [filter.kind] }, ...RED.top_flags.rows.slice(1)] },
    };
    expect(kindTotal(red, filter)).toBeNull();
    const c = input(red, filter, 1);
    expect(c.listing.total).toBeNull();
    expect(line(c)).toBe(`1 of the ${red.top_flags.rows.length} listed flags is of this kind, highest score first`);
    expect(line(c)).not.toContain('out of');
  });

  it('counts a kind the reasons panel lists against all flagged invoices of that kind', () => {
    const filter = { kind: null };
    const ofKind = RED.reasons.rows.find((r) => r.reason_kind === null)!.invoice_count;
    const c = input(RED, filter, 3);
    expect(line(c)).toBe(`3 of the ${RED.top_flags.rows.length} listed flags are of this kind, out of ${ofKind} flagged invoices of this kind in all, highest score first`);
  });
});

describe('tieNote', () => {
  // sortRows orders equal values by transaction id, ascending, in either direction.
  const tied = RED.top_flags.rows.slice(0, 3).map((r, i) => ({ ...r, score: 0.99, txn_id: 30 - i }));
  const NOTE = 'All 3 listed flags tie at score 0.9900; ties are ordered by transaction id.';

  it.each([[{ key: 'score', dir: -1 }], [{ key: 'score', dir: 1 }]] as [Sort][])('states the tie order under %j', (sort) => {
    expect(tieNote(tied, sort)).toBe(NOTE);
  });

  it.each(['amount', 'invoice_date', 'paid_on'] as const)('says nothing under the %s sort, which orders the rows itself', (key) => {
    expect(tieNote(tied, { key, dir: -1 })).toBeNull();
    expect(tieNote(tied, { key, dir: 1 })).toBeNull();
  });

  it('says nothing when the scores differ or fewer than two rows are listed', () => {
    expect(tieNote([tied[0], { ...tied[1], score: 0.5 }], BY_SCORE)).toBeNull();
    expect(tieNote(tied.slice(0, 1), BY_SCORE)).toBeNull();
  });
});
