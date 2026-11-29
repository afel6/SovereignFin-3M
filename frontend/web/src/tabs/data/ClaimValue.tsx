import { Mark } from '@/components/Mark';
import { Pending } from '@/components/Tags';
import { claimText } from '@/lib/claims';
import type { Claim } from '@/lib/types';

/** The value of one verify.py claim: its recorded text, a pending tag, or a recomputed mark beside it. */
export function ClaimView({ claim, name }: { claim: Claim | undefined; name: string }) {
  const text = claimText(claim);
  return (
    <>
      <span data-claim={name}>{claim?.pending ? <Pending /> : text}</span>
      {claim && !claim.pending && (
        <Mark kind="v" source={`Claim ${name} = ${claim.expected}, recomputed from ${claim.source}.`} />
      )}
    </>
  );
}
