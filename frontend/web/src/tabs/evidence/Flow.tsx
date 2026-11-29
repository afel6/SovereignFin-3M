import { motion } from 'motion/react';
import { DUR_MS, durS, EASE, useEntrance } from '@/lib/motion';

const STEP_S = DUR_MS.instant / 1000;
const MID_Y = 132;
const BOX_H = 56;
const TOOL_H = 44;
const TOOL_X = 290;
const TOOL_W = 190;
const HEAD_LEN = 8;
const HEAD_HALF = 4;
const LABEL =
  'A question goes to a supervisor, which runs four tools in parallel: 10-K passages, read-only SQL, anomaly scores and the knowledge graph. '
  + 'The answer is written, its numbers and citations are checked, and it returns with citations and a chart.';

const TOOLS: [string, string][] = [
  ['10-K passages', '(Qdrant)'],
  ['Named SQL, read-only', '(PostgreSQL)'],
  ['Anomaly scores', '(GBDT)'],
  ['Knowledge graph', '(graph facts)'],
];
const toolY = (i: number): number => 20 + i * 60;

function useReveal(step: number) {
  // Drawn on the tab's first visit only; still under reduced motion.
  const reduced = !useEntrance();
  const transition = { duration: durS('fast', reduced), delay: reduced ? 0 : step * STEP_S, ease: EASE.out };
  return { reduced, transition };
}

interface BoxProps { step: number; x: number; y: number; w: number; h: number; lines: string[]; accent?: boolean }

function Box({ step, x, y, w, h, lines, accent }: BoxProps) {
  const { reduced, transition } = useReveal(step);
  return (
    <motion.g initial={reduced ? false : { opacity: 0 }} animate={{ opacity: 1, transition }}>
      <rect x={x} y={y} width={w} height={h} rx={4} className={accent ? 'ev-box k' : 'ev-box'} />
      {lines.map((t, i) => (
        <text key={t} x={x + w / 2} y={y + h / 2 + 4 + (i - (lines.length - 1) / 2) * 15} textAnchor="middle" className={i === 0 ? 'lbl' : undefined}>
          {t}
        </text>
      ))}
    </motion.g>
  );
}

interface LinkProps { step: number; x1: number; y1: number; x2: number; y2: number }

/** A connector drawn from its start to its end, with an arrowhead that appears when it arrives. */
function Link({ step, x1, y1, x2, y2 }: LinkProps) {
  const { reduced, transition } = useReveal(step);
  const a = Math.atan2(y2 - y1, x2 - x1);
  const bx = x2 - HEAD_LEN * Math.cos(a);
  const by = y2 - HEAD_LEN * Math.sin(a);
  const nx = -Math.sin(a) * HEAD_HALF;
  const ny = Math.cos(a) * HEAD_HALF;
  const head = `${x2},${y2} ${bx + nx},${by + ny} ${bx - nx},${by - ny}`;
  return (
    <g>
      <motion.line
        x1={x1} y1={y1} x2={x2} y2={y2} className="ev-ar"
        initial={reduced ? false : { pathLength: 0 }} animate={{ pathLength: 1, transition }}
      />
      <motion.polygon
        points={head} style={{ fill: 'var(--ink-3)' }}
        initial={reduced ? false : { opacity: 0 }}
        animate={{ opacity: 1, transition: { ...transition, delay: transition.delay + transition.duration } }}
      />
    </g>
  );
}

/** The pipeline from question to answer; the connectors draw in step order, the boxes fade in as they are reached. */
export function Flow() {
  return (
    <svg viewBox="0 0 940 264" className="chart ev-flow" role="img" width="100%" aria-label={LABEL}>
      <Box step={0} x={10} y={MID_Y - BOX_H / 2} w={90} h={BOX_H} lines={['Question']} />
      <Link step={1} x1={100} y1={MID_Y} x2={128} y2={MID_Y} />
      <Box step={2} x={130} y={MID_Y - BOX_H / 2} w={120} h={BOX_H} lines={['Supervisor', 'plans and routes']} accent />
      {TOOLS.map((t, i) => (
        <g key={t[0]}>
          <Link step={3} x1={250} y1={MID_Y} x2={TOOL_X - 2} y2={toolY(i) + TOOL_H / 2} />
          <Box step={4} x={TOOL_X} y={toolY(i)} w={TOOL_W} h={TOOL_H} lines={t} />
          <Link step={5} x1={TOOL_X + TOOL_W} y1={toolY(i) + TOOL_H / 2} x2={518} y2={MID_Y} />
        </g>
      ))}
      <Box step={6} x={520} y={MID_Y - BOX_H / 2} w={100} h={BOX_H} lines={['Write', 'the answer']} />
      <Link step={7} x1={620} y1={MID_Y} x2={648} y2={MID_Y} />
      <Box step={8} x={650} y={MID_Y - BOX_H / 2} w={110} h={BOX_H} lines={['Check numbers', 'and citations']} />
      <Link step={9} x1={760} y1={MID_Y} x2={788} y2={MID_Y} />
      <Box step={10} x={790} y={MID_Y - BOX_H / 2} w={140} h={BOX_H} lines={['Answer with citations', 'and a chart']} accent />
    </svg>
  );
}
