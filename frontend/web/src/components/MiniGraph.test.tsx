import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import type { KgShape } from '@/lib/types';
import { MiniGraph, miniVendors } from './MiniGraph';

function kgWith(n: number): KgShape {
  const nodes: KgShape['nodes'] = [{ id: 'c', label: 'Acme', type: 'company' }];
  const edges: KgShape['edges'] = [{ source: 'c', target: 's', relation: 'operates_in_sector', source_ref: 'tickers.csv:ACME' }];
  for (let i = 0; i < n; i += 1) {
    nodes.push({ id: `v${i}`, label: `Vendor ${i}`, type: 'vendor' });
    edges.push({ source: 'c', target: `v${i}`, relation: 'supplied_by', source_ref: 'x' });
  }
  return { nodes, edges };
}

describe('MiniGraph', () => {
  it('says how many of the vendors are drawn when the list is cut', () => {
    const vendors = miniVendors(kgWith(15), 'ACME');
    render(<MiniGraph ticker="ACME" vendors={vendors} />);
    expect(screen.getByRole('img').getAttribute('aria-label')).toBe('ACME and 12 of its 15 vendors');
    expect(document.querySelectorAll('circle.node-v')).toHaveLength(12);
  });

  it('names all vendors when none are cut', () => {
    render(<MiniGraph ticker="ACME" vendors={miniVendors(kgWith(3), 'ACME')} />);
    expect(screen.getByRole('img').getAttribute('aria-label')).toBe('ACME and its 3 vendors');
  });

  it('names a single vendor in the singular', () => {
    render(<MiniGraph ticker="ACME" vendors={miniVendors(kgWith(1), 'ACME')} />);
    expect(screen.getByRole('img').getAttribute('aria-label')).toBe('ACME and its 1 vendor');
  });
});
