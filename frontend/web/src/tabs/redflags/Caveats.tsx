// The limits of these numbers, always shown with the headline.
import { Mark } from '@/components/Mark';
import { NotRecorded } from '@/components/Tags';
import { findClaim, tableRow } from '@/lib/claims';
import { fmt } from '@/lib/format';
import type { RedflagsShape, ResultsShape, WindowsPanel } from '@/lib/types';
import { ClaimView } from '../data/ClaimValue';

const CLAIM = 'rdl.test.gbdt.auprc';
const AUPRC_TABLE = 'Test AUPRC with 95% intervals';
const BLIND_ROW = 'B1b GBDT rule-blind';
const ALL_COLUMN = 1;
const RESULTS_FILE = 'evaluation/rdl/results.md';

function InSample({ windows }: { windows: RedflagsShape['windows'] }) {
  if (!windows) {
    return (
      <>
        Scores of training-window invoices are in-sample predictions; only the test window&apos;s scores are held out.
        <Mark kind="f" source={RESULTS_FILE} />
      </>
    );
  }
  return (
    <>
      {windowSentence(windows)}
      <Mark kind="q" source={`${windows.query}: flagged invoices per model window, by event time`} />
      {windows.note !== undefined && <span className="win-note" data-testid="windows-note">{` ${windows.note}`}</span>}
    </>
  );
}

const WINDOW_WORDS: Record<string, string> = {
  train: 'the training window', validation: 'validation', test: 'the held-out test window',
};

/** "a", "a and b", "a, b and c". */
function joinAnd(parts: string[]): string {
  return parts.length < 2 ? parts.join('') : `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}`;
}

/** "Of N flags, A (x%) are in the training window, B in validation and C in the held-out test window." */
export function windowSentence(windows: WindowsPanel): string {
  const outside = windows.outside?.flagged ?? 0;
  const total = windows.rows.reduce((a, r) => a + r.flagged, 0) + outside;
  const parts = windows.rows.map((r, i) => {
    const where = Object.hasOwn(WINDOW_WORDS, r.window) ? WINDOW_WORDS[r.window] : r.window;
    const share = r.window === 'train' && total > 0 ? ` (${fmt.pct(r.flagged / total, 0)})` : '';
    return `${fmt.int(r.flagged)}${share}${i === 0 ? ` ${fmt.word(r.flagged, 'is', 'are')} in ` : ' in '}${where}`;
  });
  if (windows.outside) parts.push(`${fmt.int(outside)}${parts.length === 0 ? ` ${fmt.word(outside, 'is', 'are')}` : ''} in no window`);
  return `Of ${fmt.count(total, 'flag')}, ${joinAnd(parts)}.`;
}

function Mirror({ results }: { results: ResultsShape }) {
  const claim = findClaim(results, CLAIM);
  const blind = tableRow(results, AUPRC_TABLE, BLIND_ROW)?.[ALL_COLUMN];
  return (
    <>
      Test AUPRC is <ClaimView claim={claim} name={CLAIM} />
      {'; with those features removed it is '}
      {blind === undefined ? <NotRecorded /> : blind}
      {blind !== undefined && <Mark kind="f" source={`${RESULTS_FILE}, ${AUPRC_TABLE}, ${BLIND_ROW}`} />}
      .
    </>
  );
}

export function Caveats({ windows, results }: { windows: RedflagsShape['windows']; results: ResultsShape }) {
  return (
    <aside className="caveats" aria-label="Limits of these numbers">
      <p><strong>Synthetic data</strong>A seeded generator made these invoices and payments and injected the anomalies.</p>
      <p><strong>Rank score</strong>The score orders invoices by suspicion; it is not a probability.</p>
      <p><strong>Mostly in-sample</strong><InSample windows={windows} /></p>
      <p><strong>Features mirror the rules</strong><Mirror results={results} /></p>
    </aside>
  );
}
