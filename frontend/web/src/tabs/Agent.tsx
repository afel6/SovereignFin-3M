import { useRef, useState } from 'react';
import { useApp } from '@/app/context';
import { AnswerCard, viewOfReply, WaitingCard } from './agent/AnswerCard';
import { AskForm, usePrefill } from './agent/AskForm';
import RecordedList from './agent/RecordedList';
import { StreamRail } from './agent/Trace';
import { useAskCards, type Card } from './agent/useAskCards';

const STOPPED = 'Stopped: a newer question was asked.';

function CardBody({ card }: { card: Card }) {
  if (card.state === 'waiting') {
    if (card.via === 'ask') return <WaitingCard question={card.question} startedAt={card.startedAt} />;
    return (
      <div>
        <h4 className="ag-title" tabIndex={-1}>{card.question}</h4>
        <StreamRail steps={card.steps} startedAt={card.startedAt} />
      </div>
    );
  }
  if (card.state === 'error' || card.state === 'stopped') {
    return (
      <div>
        <h4 className="ag-title" tabIndex={-1}>{card.question}</h4>
        {card.steps.length > 0 && <StreamRail steps={card.steps} startedAt={null} />}
        {card.state === 'error' ? <p role="alert">{card.error}</p> : <p className="note">{STOPPED}</p>}
      </div>
    );
  }
  // The streamed steps were lit as they ran, so only a reply from POST /ask draws its trace again.
  return card.reply ? <AnswerCard view={viewOfReply(card.question, card.reply)} animateIn drawTrace={card.via === 'ask'} /> : null;
}

/** Live mode: ask the agent; every question gets its own card, filled when its own reply arrives. */
function LiveAgent() {
  const { agentPrefill } = useApp();
  const { cards, note, setNote, send } = useAskCards();
  const [text, setText] = useState('');
  const [landing, setLanding] = useState(0);
  const input = useRef<HTMLTextAreaElement>(null);

  usePrefill(agentPrefill, (q) => {
    setText(q);
    setNote('');
    setLanding((n) => n + 1);
    input.current?.focus();
    input.current?.scrollIntoView?.({ block: 'nearest' });
  });

  return (
    <div className="grid-12">
      <section className="panel span-4">
        <h3>Ask the agent</h3>
        <AskForm
          text={text}
          onText={setText}
          onAsk={() => send(text)}
          onChip={(q) => { setText(q); send(q); }}
          note={note}
          inputRef={input}
          landing={landing}
        />
      </section>
      <section className="panel span-8">
        <h3>Replies</h3>
        {cards.length === 0 && <p className="note">Replies appear here.</p>}
        {cards.map((card) => <CardBody key={card.id} card={card} />)}
      </section>
    </div>
  );
}

export default function Agent() {
  const { mode } = useApp();
  return mode === 'live' ? <LiveAgent /> : <RecordedList />;
}
