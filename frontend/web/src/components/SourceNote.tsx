import { useEffect } from 'react';
import { toast } from 'sonner';
import { fmt } from '@/lib/format';
import { SNAPSHOT, type Sourced } from '@/lib/source';

const toasted = new Set<string>();

/** Says so when a live request failed and the page shows the recorded snapshot instead; one toast per distinct text. */
export function SourceNote({ sourced }: { sourced: Pick<Sourced<unknown>, 'error'> }) {
  const { error } = sourced;
  useEffect(() => {
    if (error === null || toasted.has(error)) return;
    toasted.add(error);
    toast.warning(error);
  }, [error]);
  if (error === null) return null;
  return (
    <p className="note" role="status">
      Live data unavailable ({error}). Showing the recorded snapshot from {fmt.date(SNAPSHOT.generated_at.slice(0, 10))}.
    </p>
  );
}
