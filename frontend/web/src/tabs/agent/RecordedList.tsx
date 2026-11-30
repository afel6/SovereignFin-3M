import { useEffect, useMemo, useRef, useState } from 'react';
import { RECORDED } from '@/lib/source';
import type { RecordedAnswer } from '@/lib/types';
import { AnswerCard, viewOfRecorded } from './AnswerCard';
import { ALL_KINDS, RecordedPicker, type Group } from './RecordedPicker';
import { useRecordedPrefill } from './useRecordedPrefill';

/** Recorded mode: choose a saved reply by group, kind and question; shows no input. */
export default function RecordedList() {
  const [group, setGroup] = useState<Group>('sample');
  const [kind, setKind] = useState(ALL_KINDS);
  const [picked, setPicked] = useState<RecordedAnswer | null>(
    RECORDED.answers.find((a) => a.group === 'sample') ?? RECORDED.answers[0] ?? null,
  );
  const [focusTick, setFocusTick] = useState(0);
  const title = useRef<HTMLHeadingElement>(null);

  useEffect(() => {
    if (focusTick > 0) title.current?.focus();
  }, [focusTick]);

  const { missing, clearMissing } = useRecordedPrefill((hit) => {
    setGroup(hit.group);
    setKind(ALL_KINDS);
    setPicked(hit);
    setFocusTick((n) => n + 1);
  });

  const inGroup = useMemo(() => RECORDED.answers.filter((a) => a.group === group), [group]);
  const kinds = useMemo(() => [...new Set(inGroup.map((a) => a.kind))], [inGroup]);
  const shown = missing
    ? RECORDED.answers.filter((a) => missing.ids.has(a.id))
    : inGroup.filter((a) => kind === ALL_KINDS || a.kind === kind);

  return (
    <div className="grid-12">
      <RecordedPicker
        group={group}
        kind={kind}
        kinds={kinds}
        shown={shown}
        pickedId={picked?.id ?? null}
        missing={missing}
        onGroup={(g) => { setGroup(g); setKind(ALL_KINDS); clearMissing(); }}
        onKind={(k) => { setKind(k); clearMissing(); }}
        onPick={(a) => { setPicked(a); setFocusTick((n) => n + 1); }}
        onShowAll={clearMissing}
      />
      <section className="panel span-8">
        <h3>Recorded answer</h3>
        {picked ? (
          <AnswerCard key={picked.id} view={viewOfRecorded(picked)} titleRef={title} />
        ) : (
          <p className="note">No recorded answers.</p>
        )}
      </section>
    </div>
  );
}
