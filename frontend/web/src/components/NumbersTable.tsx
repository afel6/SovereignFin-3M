export interface NumbersTableProps {
  caption: string;
  columns: string[];
  rows: (string | number)[][];
}

/** The numbers behind a chart, as a table folded away until asked for. */
export function NumbersTable({ caption, columns, rows }: NumbersTableProps) {
  return (
    <details>
      <summary>Show the numbers</summary>
      <div className="tbl-wrap">
        <table>
          <caption>{caption}</caption>
          <thead>
            <tr>{columns.map((c, i) => <th key={i} scope="col">{c}</th>)}</tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i}>{r.map((v, j) => <td key={j} className={typeof v === 'number' ? 'num' : undefined}>{v}</td>)}</tr>
            ))}
          </tbody>
        </table>
      </div>
    </details>
  );
}
