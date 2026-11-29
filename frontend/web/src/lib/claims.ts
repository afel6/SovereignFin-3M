// Reads python verify.py claims from the results shape. A pending claim is never shown as a number.
import type { Claim, ResultsShape } from './types';

export const PENDING_TEXT = 'pending the final run';

export function findClaim(results: ResultsShape, name: string): Claim | undefined {
  return results.claims.find((c) => c.name === name);
}

/** The text a claim shows: its expected value verbatim, or the pending phrase (never "TODO"). */
export function claimText(claim: Claim | undefined): string {
  if (claim === undefined) return 'not recorded';
  return claim.pending ? PENDING_TEXT : claim.expected;
}

/** One row of a committed results table by its first cell, or undefined. */
export function tableRow(results: ResultsShape, title: string, first: string): string[] | undefined {
  return results.tables.find((t) => t.title === title)?.rows.find((r) => r[0] === first);
}
