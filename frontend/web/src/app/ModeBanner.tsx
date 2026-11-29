import { fmt } from '@/lib/format';
import { SNAPSHOT, type Mode } from '@/lib/source';
import type { HealthReply } from '@/lib/types';

const DOWN_TEXT: [keyof HealthReply['components'], string][] = [
  ['postgres', 'Postgres is down: dashboard panels show the recorded snapshot.'],
  ['llm', 'The language model is down: questions to the agent will fail.'],
  ['qdrant', 'Qdrant is down: questions about 10-K filings will fail.'],
];

const BAND = 'mt-4 grid gap-1 rounded-md bg-muted px-4 py-3 text-[13px] text-muted-foreground [&_p]:m-0';

/** The band under the header: says when the page shows the recorded snapshot or a live component is down. */
export function ModeBanner({ mode, health }: { mode: Mode; health: HealthReply | null }) {
  if (mode === 'recorded') {
    return (
      <div className={BAND}>
        <p role="status">
          Recorded snapshot: no local server answered, so this page shows data saved on{' '}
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
