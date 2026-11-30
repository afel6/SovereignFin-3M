import { useCallback, useEffect, useRef, useState } from 'react';
import { THREAD_ID } from '@/app/thread';
import { MSG, questionProblem } from '@/lib/source';
import { askLive, type StreamStep } from '@/lib/stream';
import type { AskResponse } from '@/lib/types';

export interface Card {
  id: number;
  question: string;
  /** stopped: a newer question was asked before this one's reply arrived, so its request was aborted. */
  state: 'waiting' | 'done' | 'error' | 'stopped';
  startedAt: number;
  /** stream: steps arrive as events; ask: the reply comes whole from POST /ask (the stream could not be used). */
  via: 'stream' | 'ask';
  /** The step events received so far, one entry per step in the order each first arrived. */
  steps: StreamStep[];
  reply?: AskResponse;
  error?: string;
}

/** The steps with `step` folded in: a later event of a step replaces its entry in place, a new step is added last. */
export function withStep(steps: StreamStep[], step: StreamStep): StreamStep[] {
  const at = steps.findIndex((s) => s.step === step.step);
  return at < 0 ? [...steps, step] : steps.map((s, i) => (i === at ? step : s));
}

/** The cards of the questions asked so far, newest first. A new question aborts the one still running. */
export function useAskCards(): { cards: Card[]; note: string; setNote: (note: string) => void; send: (question: string) => void } {
  const [note, setNote] = useState('');
  const [cards, setCards] = useState<Card[]>([]);
  const aborts = useRef(new Map<number, AbortController>());
  const nextId = useRef(1);

  useEffect(() => {
    const open = aborts.current;
    return () => { open.forEach((c) => c.abort()); open.clear(); };
  }, []);

  const patch = useCallback((id: number, change: (c: Card) => Partial<Card>) => {
    setCards((prev) => prev.map((c) => (c.id === id ? { ...c, ...change(c) } : c)));
  }, []);

  const stopRunning = useCallback(() => {
    const open = [...aborts.current.keys()];
    aborts.current.forEach((c) => c.abort());
    aborts.current.clear();
    setCards((prev) => prev.map((c) => (open.includes(c.id) && c.state === 'waiting' ? { ...c, state: 'stopped' } : c)));
  }, []);

  const send = useCallback((question: string) => {
    const problem = questionProblem(question);
    setNote(problem ?? '');
    if (problem !== null) return;
    stopRunning();
    const id = nextId.current++;
    const controller = new AbortController();
    aborts.current.set(id, controller);
    setCards((prev) => [{ id, question, state: 'waiting', startedAt: performance.now(), via: 'stream', steps: [] }, ...prev]);
    const live = (): boolean => !controller.signal.aborted;
    askLive(question, THREAD_ID, controller.signal, {
      onStep: (step) => { if (live()) patch(id, (c) => ({ steps: withStep(c.steps, step) })); },
      onFallback: () => { if (live()) patch(id, () => ({ via: 'ask' })); },
    })
      .catch(() => ({ ok: false as const, error: MSG.network }))
      .then((res) => {
        if (!live()) return;
        aborts.current.delete(id);
        patch(id, () => (res.ok ? { state: 'done', reply: res.reply } : { state: 'error', error: res.error }));
      });
  }, [patch, stopRunning]);

  return { cards, note, setNote, send };
}
