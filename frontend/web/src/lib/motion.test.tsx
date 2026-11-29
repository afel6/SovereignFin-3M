import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { EntranceScope, useEntrance } from '@/lib/motion';
import { reduceMotion } from '@/test/reducedMotion';

function Probe() {
  return <p>{useEntrance() ? 'plays' : 'still'}</p>;
}

// The page session lasts as long as this test file: each test mounts tabs no other test has mounted.
describe('useEntrance', () => {
  it('plays on the first mount of a tab in this session and never on a return to it', () => {
    const first = render(<EntranceScope name="flags"><Probe /></EntranceScope>);
    expect(screen.getByText('plays')).toBeInTheDocument();
    first.unmount();
    render(<EntranceScope name="flags"><Probe /></EntranceScope>);
    expect(screen.getByText('still')).toBeInTheDocument();
  });

  it('keeps a separate first visit for each tab', () => {
    render(<EntranceScope name="data"><Probe /></EntranceScope>).unmount();
    render(<EntranceScope name="evidence"><Probe /></EntranceScope>);
    expect(screen.getByText('plays')).toBeInTheDocument();
  });

  it('keeps playing for the whole first mount, content that arrives later included', () => {
    const view = render(<EntranceScope name="agent"><span /></EntranceScope>);
    view.rerender(<EntranceScope name="agent"><Probe /></EntranceScope>);
    expect(screen.getByText('plays')).toBeInTheDocument();
  });

  it('never plays under reduced motion', () => {
    reduceMotion();
    render(<EntranceScope name="graph"><Probe /></EntranceScope>);
    expect(screen.getByText('still')).toBeInTheDocument();
  });

  it('plays outside any tab scope (a part drawn on its own)', () => {
    render(<Probe />);
    expect(screen.getByText('plays')).toBeInTheDocument();
  });
});
