// The colour theme choice: kept in localStorage and mirrored on the page root as data-theme.
export type Theme = 'system' | 'light' | 'dark';

const KEY = 'sf-theme';
const ORDER: Theme[] = ['system', 'light', 'dark'];

function isTheme(v: unknown): v is Theme {
  return typeof v === 'string' && (ORDER as string[]).includes(v);
}

export function readTheme(): Theme {
  try {
    const saved = localStorage.getItem(KEY);
    return isTheme(saved) ? saved : 'system';
  } catch {
    return 'system';
  }
}

/** Applies the theme to the page; returns false when the browser blocked saving it (it still applies for this visit). */
export function applyTheme(t: Theme): boolean {
  const root = document.documentElement;
  if (t === 'system') delete root.dataset.theme;
  else root.dataset.theme = t;
  try {
    localStorage.setItem(KEY, t);
    return true;
  } catch {
    return false;
  }
}

export function nextTheme(t: Theme): Theme {
  return ORDER[(ORDER.indexOf(t) + 1) % ORDER.length];
}
