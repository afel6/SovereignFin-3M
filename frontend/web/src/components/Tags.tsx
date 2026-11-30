import { PENDING_TEXT } from '@/lib/claims';

/** Shown where the final run has not produced a value yet. */
export function Pending() {
  return <span className="ph">{PENDING_TEXT}</span>;
}

/** Shown where a recorded answer does not hold a part. */
export function NotRecorded() {
  return <span className="ph">not recorded</span>;
}
