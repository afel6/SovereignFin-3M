// The limits of these numbers, always shown with the headline.
import { Mark } from '@/components/Mark';
import { NotRecorded } from '@/components/Tags';
import { findClaim, tableRow } from '@/lib/claims';
import { fmt } from '@/lib/format';
import type { RedflagsShape, ResultsShape } from '@/lib/types';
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
  const flaggedIn = (w: string): number => windows.rows.find((r) => r.window === w)?.flagged ?? 0;
  const total = windows.rows.reduce((a, r) => a + r.flagged, 0);
  const train = flaggedIn('train');
  return (
    <>
      {`${fmt.int(train)} of ${fmt.int(total)} flags (${fmt.pct(total > 0 ? train / total : 0, 0)}) fall in the training window; ${fmt.int(flaggedIn('test'))} are in the held-out test window.`}
      <Mark kind="q" source={`${windows.query}: flagged invoices per model window, by event time`} />
    </>
  );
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
