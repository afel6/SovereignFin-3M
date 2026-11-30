import { ClaimView } from '@/tabs/data/ClaimValue';
import type { Claim } from '@/lib/types';

function refs(c: Claim): string {
  return [c.readme, c.slide === null ? null : `slide: ${c.slide}`].filter((x): x is string => x !== null && x !== '').join('; ');
}

/** Every claim python verify.py recomputes: its value, the file it comes from and where the README or slides cite it. */
export function ClaimsTable({ claims }: { claims: Claim[] }) {
  return (
    <div className="tbl-wrap">
      <table className="flags ev-claims">
        <caption className="sr">Claims recomputed by verify.py</caption>
        <thead>
          <tr>{['Claim', 'Value', 'Source', 'Cited in'].map((t) => <th key={t} scope="col">{t}</th>)}</tr>
        </thead>
        <tbody>
          {claims.map((c) => (
            <tr key={c.name}>
              <td data-label="Claim">{c.name}</td>
              <td data-label="Value"><ClaimView claim={c} name={c.name} /></td>
              <td data-label="Source">{c.source}</td>
              <td data-label="Cited in">{refs(c)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
