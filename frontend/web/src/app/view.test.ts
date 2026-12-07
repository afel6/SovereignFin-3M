import { describe, expect, it } from 'vitest';
import { consoleAsk, consolePage, readView } from '@/app/view';

describe('readView', () => {
  it('shows the graph alone only for view=graph in the query string', () => {
    expect(readView('?view=graph').graphOnly).toBe(true);
    expect(readView('?theme=light&view=graph').graphOnly).toBe(true);
  });

  it.each(['', '?view=', '?view=Graph', '?view=graphs', '?view=agent', '?theme=dark', '?graph'])(
    'shows the whole app for %j',
    (search) => {
      expect(readView(search).graphOnly).toBe(false);
    },
  );

  it.each([['?view=graph&theme=light', 'light'], ['?view=graph&theme=dark', 'dark']] as const)(
    'takes the theme from %s',
    (search, theme) => {
      expect(readView(search).theme).toBe(theme);
    },
  );

  it.each(['?view=graph', '?view=graph&theme=', '?view=graph&theme=Light', '?view=graph&theme=system', '?view=graph&theme=blue'])(
    'falls to dark for %s',
    (search) => {
      expect(readView(search).theme).toBe('dark');
    },
  );
});

describe('consolePage', () => {
  it('from disk, points at the Console file beside the app folder, whatever the mode', () => {
    expect(consolePage('file:', 'recorded')).toBe('../../finance-preview/index.html');
    expect(consolePage('file:', 'live')).toBe('../../finance-preview/index.html');
  });

  it('served by the live server, points at /finance', () => {
    expect(consolePage('http:', 'live')).toBe('/finance');
    expect(consolePage('https:', 'live')).toBe('/finance');
  });

  it('anywhere else (GitHub Pages, or an address whose health check failed), points at the Pages copy', () => {
    expect(consolePage('https:', 'recorded')).toBe('../finance/');
    expect(consolePage('http:', 'recorded')).toBe('../finance/');
  });
});

describe('consoleAsk', () => {
  it("opens the Ask page about a company's ticker", () => {
    expect(consoleAsk('../finance/', 'HLT', 'dark')).toBe('../finance/#/ask?c=HLT');
    expect(consoleAsk('/finance', 'BRK-B', 'dark')).toBe('/finance#/ask?c=BRK-B');
  });

  it('encodes the ticker for the address', () => {
    expect(consoleAsk('/finance', 'A&B C', 'dark')).toBe('/finance#/ask?c=A%26B%20C');
  });

  it('opens the Ask page about all entities when there is no ticker', () => {
    expect(consoleAsk('../../finance-preview/index.html', null, 'dark')).toBe('../../finance-preview/index.html#/ask');
  });

  it('opens it in the light theme after the ticker, in the Console\'s own order', () => {
    expect(consoleAsk('../finance/', 'HLT', 'light')).toBe('../finance/#/ask?c=HLT&t=light');
    expect(consoleAsk('/finance', 'A&B C', 'light')).toBe('/finance#/ask?c=A%26B%20C&t=light');
  });

  it('opens it about all entities in the light theme when there is no ticker', () => {
    expect(consoleAsk('../finance/', null, 'light')).toBe('../finance/#/ask?t=light');
  });

  it('passes an empty ticker on as it is, in either theme', () => {
    expect(consoleAsk('/finance', '', 'dark')).toBe('/finance#/ask?c=');
    expect(consoleAsk('/finance', '', 'light')).toBe('/finance#/ask?c=&t=light');
  });
});
