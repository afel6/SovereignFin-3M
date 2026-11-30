import { Button } from '@/components/ui/button';
import type { RecordedAnswer } from '@/lib/types';
import type { Missing } from './useRecordedPrefill';

export type Group = RecordedAnswer['group'];
export const ALL_KINDS = '';
const GROUPS: { id: Group; label: string }[] = [
  { id: 'sample', label: 'Full replies' },
  { id: 'benchmark', label: 'Benchmark' },
  { id: 'kg', label: 'Knowledge graph' },
];
const NOTE_TOP = 'Recorded answers: this page replays replies saved from the live system; it sends nothing.';
const LIST_MAX_HEIGHT = '28rem';

export interface RecordedPickerProps {
  group: Group;
  kind: string;
  kinds: string[];
  shown: RecordedAnswer[];
  pickedId: string | null;
  missing: Missing | null;
  onGroup: (group: Group) => void;
  onKind: (kind: string) => void;
  onPick: (answer: RecordedAnswer) => void;
  onShowAll: () => void;
}

function Filters(p: RecordedPickerProps) {
  return (
    <div className="chips">
      <label>
        Group{' '}
        <select name="recorded-group" value={p.group} onChange={(e) => p.onGroup(e.target.value as Group)}>
          {GROUPS.map((g) => <option key={g.id} value={g.id}>{g.label}</option>)}
        </select>
      </label>
      <label>
        Kind{' '}
        <select name="recorded-kind" value={p.kind} onChange={(e) => p.onKind(e.target.value)}>
          <option value={ALL_KINDS}>All kinds</option>
          {p.kinds.map((k) => <option key={k} value={k}>{k}</option>)}
        </select>
      </label>
      {p.missing && <Button onClick={p.onShowAll}>Show all recorded answers</Button>}
    </div>
  );
}

/** The group and kind filters and the list of recorded questions to choose from. */
export function RecordedPicker(p: RecordedPickerProps) {
  return (
    <section className="panel span-4">
      <h3>Questions</h3>
      <p className="note">{NOTE_TOP}</p>
      {p.missing && (
        <p className="note" role="status">
          {`No recorded answer for “${p.missing.question}”. Opened from the local server at /app, this tab sends questions to the agent.`}
        </p>
      )}
      <Filters {...p} />
      <div className="ag-list" style={{ maxHeight: LIST_MAX_HEIGHT, overflowY: 'auto' }}>
        {p.shown.map((a) => (
          <Button
            key={a.id}
            variant="chip"
            className="ag-chip"
            aria-pressed={p.pickedId === a.id}
            onClick={() => p.onPick(a)}
          >
            {a.question}
          </Button>
        ))}
      </div>
    </section>
  );
}
