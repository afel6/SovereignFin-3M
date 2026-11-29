import { screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

vi.mock('@/lib/webgl', () => ({ hasWebGL: () => false }));
vi.mock('@/tabs/graph/Graph3D', () => ({
  default: () => {
    throw new Error('3D must not load');
  },
}));

import { NOTE } from '@/lib/graph';
import Graph from '@/tabs/Graph';
import { renderInApp } from '@/test/renderInApp';

describe('Graph tab without WebGL', () => {
  it('draws the 2D canvas with the note and no 3D', async () => {
    window.innerWidth = 1280;
    renderInApp(<Graph active />);
    expect(await screen.findByText('3D needs WebGL; showing 2D.')).toBeInTheDocument();
    expect(NOTE.noWebgl).toBe('3D needs WebGL; showing 2D.');
    expect(screen.getByLabelText('Knowledge graph, drawn in 2D').tagName).toBe('CANVAS');
    expect(screen.getByRole('button', { name: 'Flat view' })).toBeDisabled();
  });
});
