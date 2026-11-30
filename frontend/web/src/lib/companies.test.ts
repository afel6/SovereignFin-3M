import { describe, expect, it } from 'vitest';
import { SNAPSHOT } from '@/lib/source';
import { companyNames, companyNode, companyTickers } from '@/lib/companies';
import type { KgShape } from '@/lib/types';

const COMPANY_COUNT = 69;

describe('companies', () => {
  it('maps tickers to company names', () => {
    const names = companyNames(SNAPSHOT.kg);
    expect(names.get('AAPL')).toBe('Apple Inc.');
    expect(names.size).toBe(COMPANY_COUNT);
  });

  it('finds the company node of a ticker', () => {
    expect(companyNode(SNAPSHOT.kg, 'AAPL')?.label).toBe('Apple Inc.');
    expect(companyNode(SNAPSHOT.kg, 'NOPE')).toBeUndefined();
  });

  it('ignores an operates_in_sector edge whose source_ref is malformed', () => {
    const kg: KgShape = {
      nodes: [
        { id: 'c1', label: 'One Inc.', type: 'company' },
        { id: 'c2', label: 'Two Inc.', type: 'company' },
        { id: 's', label: 'Sector', type: 'sector' },
      ],
      edges: [
        { source: 'c1', target: 's', relation: 'operates_in_sector', source_ref: 'tickers.csv:ONE' },
        { source: 'c2', target: 's', relation: 'operates_in_sector', source_ref: 'garbage' },
      ],
    };
    const tickers = companyTickers(kg);
    expect(tickers.get('c1')).toBe('ONE');
    expect(tickers.has('c2')).toBe(false);
    expect([...companyNames(kg).keys()]).toEqual(['ONE']);
  });
});
