import { useCallback, useEffect, useRef, useState } from 'react';
import { THREAD_ID } from '@/app/thread';
import { ask, MSG, questionProblem } from '@/lib/source';
import type { AskResponse } from '@/lib/types';

export interface Card {
  id: number;
  question: string;
  state: 'waiting' | 'done' | 'error';
  startedAt: number;
  reply?: AskResponse;
  error?: string;
}

/** The cards of the questions asked so far, newest first; each fills when its own reply arrives. */
export function useAskCards(): { cards: Card[]; note: string; setNote: (note: string) => void; send: (question: string) => void } {
  const [note, setNote] = useState('');
  const [cards, setCards] = useState<Card[]>([]);
  const aborts = useRef(new Map<number, AbortController>());
  const nextId = useRef(1);

  useEffect(() => {
    const open = aborts.current;
    return () => { open.forEach((c) => c.abort()); open.clear(); };
  }, []);

  const settle = useCallback((id: number, patch: Partial<Card>) => {
    setCards((prev) => prev.map((c) => (c.id === id ? { ...c, ...patch } : c)));
  }, []);

  const send = useCallback((question: string) => {
    const problem = questionProblem(question);
    setNote(problem ?? '');
    if (problem !== null) return;
    const id = nextId.current++;
    const controller = new AbortController();
    aborts.current.set(id, controller);
    setCards((prev) => [{ id, question, state: 'waiting', startedAt: performance.now() }, ...prev]);
    ask(question, THREAD_ID, controller.signal)
      .catch(() => ({ ok: false as const, error: MSG.network }))
      .then((res) => {
        aborts.current.delete(id);
        if (controller.signal.aborted) return;
        settle(id, res.ok ? { state: 'done', reply: res.reply } : { state: 'error', error: res.error });
      });
  }, [settle]);

  return { cards, note, setNote, send };
}
