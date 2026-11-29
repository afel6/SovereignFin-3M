import { useShape } from '@/app/useShape';
import { Mark, type MarkKind } from '@/components/Mark';
import { Panel } from '@/components/Panel';
import { SourceNote } from '@/components/SourceNote';
import { RECORDED } from '@/lib/source';
import { ClaimsTable } from './evidence/ClaimsTable';
import { Flow } from './evidence/Flow';

const KEYS: { kind: MarkKind; source: string; meaning: string }[] = [
  { kind: 'v', source: 'python verify.py', meaning: 'Recomputed by python verify.py from committed per-row files, so the value matches its source.' },
  { kind: 'q', source: 'a named read-only query', meaning: 'Summed by a read-only database query; the source line names the query.' },
  { kind: 'f', source: 'a committed results file', meaning: 'Read from a committed results file; the source line names the file.' },
];

export default function Evidence() {
  const results = useShape('results');
  if (!results) return <p role="status">Loading the evidence.</p>;
  return (
    <>
      <SourceNote sourced={results} />
      <div className="grid-12">
        <section className="panel">
          <h3>How it works</h3>
          <div className="ev-scroll"><Flow /></div>
        </section>
        <Panel title="Known limits" source="README.md, Known limitations" kind="f">
          <ul className="ev-limits">
            {RECORDED.limits.map((l) => <li key={l.title}><span style={{ fontWeight: 600 }}>{l.title}</span> {l.text}</li>)}
          </ul>
        </Panel>
        <Panel title="Claims" source="python verify.py, recomputed from committed per-row files" kind="v">
          <ClaimsTable claims={results.data.claims} />
        </Panel>
        <section className="panel">
          <h3>Where the numbers come from</h3>
          <ul className="ev-keys">
            {KEYS.map((k) => <li key={k.kind}><Mark kind={k.kind} source={k.source} />{k.meaning}</li>)}
          </ul>
        </section>
      </div>
    </>
  );
}
