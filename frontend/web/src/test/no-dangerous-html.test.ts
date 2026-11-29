// No source file under src may build markup from text.
import { describe, expect, it } from 'vitest';

const BANNED = ['dangerouslySetInnerHTML', '.innerHTML', 'outerHTML', 'insertAdjacentHTML', 'document.write', 'react-markdown', 'marked('];

// Every .ts/.tsx source file as text, tests and src/test excluded.
const sources = import.meta.glob<string>(
  ['/src/**/*.{ts,tsx}', '!/src/**/*.test.*', '!/src/test/**'],
  { query: '?raw', import: 'default', eager: true },
);
const paths = Object.keys(sources);

describe('no dangerous html', () => {
  it('scans a non-empty file list that includes the Agent tab', () => {
    expect(paths.length).toBeGreaterThan(0);
    expect(paths).toContain('/src/tabs/Agent.tsx');
  });
  it.each(BANNED)('no file contains %s', (word) => {
    const hits = paths.filter((p) => sources[p].includes(word));
    expect(hits).toEqual([]);
  });
});
