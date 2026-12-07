// The selected node and the facts that mention it, with a way to ask the agent about it.
import { fmt } from '@/lib/format';
import { factsOf } from '@/lib/graph';
import { companyTickers } from '@/lib/companies';
import type { KgNode, KgShape } from '@/lib/types';
import { useApp } from '@/app/context';
import { RELATION_WORDS } from './shared';

export function questionFor(node: KgNode): string {
  // The planner sends "Which vendors does X pay late?" to the database; this question goes to the knowledge graph.
  if (node.type === 'company') return `Which companies share a vendor with ${node.label}?`;
  if (node.type === 'vendor') return `Which companies buy from ${node.label}?`;
  return `Which companies operate in ${node.label}?`;
}

interface FactsPanelProps { kg: KgShape; node: KgNode | null }

/** In the graph-only view a link to the Console's Ask page in the top window; in the whole app, the Agent tab. */
function AskTheAgent({ node, ticker }: { node: KgNode; ticker: string | undefined }) {
  const { askAgent, consoleAsk } = useApp();
  if (consoleAsk !== null) {
    return <a className="btn btn-primary" href={consoleAsk(ticker ?? null)} target="_top">Ask the agent</a>;
  }
  return <button type="button" className="btn btn-primary" onClick={() => askAgent(questionFor(node))}>Ask the agent</button>;
}

export default function FactsPanel({ kg, node }: FactsPanelProps) {
  const { openCompany } = useApp();
  if (node === null) return <p className="note">Select a node to see the facts about it.</p>;
  const facts = factsOf(kg, node.id);
  const ticker = node.type === 'company' ? companyTickers(kg).get(node.id) : undefined;
  const detail = node.type === 'company' && node.sector ? `company, ${node.sector}` : node.type;
  return (
    <section className="kg-side" aria-label="Facts about this node">
      <h4 className="kg-name">{node.label}</h4>
      <span className="tag">{detail}</span>
      <p className="note" role="status">{`${fmt.count(facts.length, 'fact')} ${fmt.word(facts.length, 'mentions', 'mention')} this node`}</p>
      <AskTheAgent node={node} ticker={ticker} />
      {ticker !== undefined && (
        <p>
          <button type="button" className="linkish" onClick={(e) => openCompany(ticker, e.currentTarget)}>Open company</button>
        </p>
      )}
      <ul className="dr-list kg-facts" tabIndex={0} aria-label="Facts">
        {facts.map((f, i) => (
          <li key={`${f.relation}:${f.direction}:${f.other.id}:${i}`}>
            {f.direction === 'out' ? `${RELATION_WORDS[f.relation]} ${f.other.label}` : `${f.other.label} ${RELATION_WORDS[f.relation]} ${node.label}`}
            <small>{`source: ${f.source_ref}`}</small>
          </li>
        ))}
      </ul>
    </section>
  );
}
