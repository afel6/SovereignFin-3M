import { fmt } from '@/lib/format';
import { recordedReason, SNAPSHOT, type Mode, type RecordedReason } from '@/lib/source';
import type { HealthReply } from '@/lib/types';

/** Panels with their own files (knowledge graph, results) and data the server built before stay live. */
export const POSTGRES_DOWN_PANELS = 'panels the server cannot fill from the database show';
const DOWN_TEXT: [keyof HealthReply['components'], string][] = [
  ['postgres', `Postgres is down: ${POSTGRES_DOWN_PANELS} the recorded snapshot.`],
  ['llm', 'The language model is down: questions to the agent will fail.'],
  ['qdrant', 'Qdrant is down: questions about 10-K filings will fail.'],
];

const BAND = 'mt-4 grid gap-1 rounded-md bg-muted px-4 py-3 text-[13px] text-muted-foreground [&_p]:m-0';
/** What the page did before it fell back to the snapshot, up to "data saved on <date>". */
const RECORDED_WHY: Record<RecordedReason, string> = {
  disk: 'opened from a file, this page asks no server and shows',
  // A failed or late request and a reply that is no health reply (a file server's 404, a proxy's 5xx, a page sent
  // for every path) all fit these words.
  local: 'this local address gave no health reply, so this page shows',
  elsewhere: 'this page did not come from the local server, and its address gave no health reply, so it shows',
};

/** The band under the header: says when the page shows the recorded snapshot or a live component is down. */
export function ModeBanner({ mode, health }: { mode: Mode; health: HealthReply | null }) {
  if (mode === 'recorded') {
    return (
      <div className={BAND}>
        <p role="status">
          Recorded snapshot: {RECORDED_WHY[recordedReason()]} data saved on{' '}
          {fmt.date(SNAPSHOT.generated_at.slice(0, 10))} (code {SNAPSHOT.code_version}). The Agent tab replays recorded answers.
        </p>
      </div>
    );
  }
  if (health?.status !== 'degraded') return null;
  const lines = DOWN_TEXT.filter(([name]) => health.components[name] === 'down');
  if (lines.length === 0) return null;
  return (
    <div className={BAND}>
      {lines.map(([name, text]) => <p key={name} role="status">{text}</p>)}
    </div>
  );
}
