import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { PENDING_TEXT } from '@/lib/claims';
import type { ResultsShape } from '@/lib/types';
import { Caveats } from './Caveats';

const claim = (pending: boolean) => ({
  name: 'rdl.test.gbdt.auprc', expected: pending ? 'TODO' : '0.91', source: 'verify.py', readme: null, slide: null, pending,
});
const results = (pending: boolean): ResultsShape => ({ claims: [claim(pending)], tables: [] });

describe('Caveats', () => {
  it('shows the pending text and no recomputed mark for a pending claim', () => {
    render(<Caveats windows={undefined} results={results(true)} />);
    expect(screen.getByText(PENDING_TEXT)).toBeTruthy();
    expect(screen.queryByRole('button', { name: /Recomputed by python verify.py/ })).toBeNull();
  });

  it('shows the value and the recomputed mark for a settled claim', () => {
    render(<Caveats windows={undefined} results={results(false)} />);
    expect(screen.getByText('0.91')).toBeTruthy();
    expect(screen.getByRole('button', { name: /Recomputed by python verify.py/ })).toBeTruthy();
  });
});
