import { act } from '@testing-library/react';
import { frameData, MotionGlobalConfig, processFrame } from 'motion/react';
import { onTestFinished } from 'vitest';

/** Plays this many frames per advance: the first resolves the keyframes of animations that just started. */
const FRAMES_PER_ADVANCE = 2;

/** Holds motion's clock still for the rest of this test: an animation moves only when the test plays time on with
 * `advance(ms)`, so no assertion depends on how fast the machine runs. */
export function holdMotionClock(): { advance: (ms: number) => Promise<void> } {
  MotionGlobalConfig.useManualTiming = true;
  onTestFinished(() => { MotionGlobalConfig.useManualTiming = false; });
  return {
    advance: async (ms) => {
      for (let i = 1; i <= FRAMES_PER_ADVANCE; i += 1) {
        await act(async () => { processFrame(frameData.timestamp + ms / FRAMES_PER_ADVANCE); });
      }
    },
  };
}
