import { render } from '@testing-library/react';
import type { ReactElement, ReactNode } from 'react';
import { vi } from 'vitest';
import { AppContext, type AppState } from '@/app/context';

/** Renders `ui` inside the app context; returns render's result plus the state, whose actions are vi.fn() spies. */
export function renderInApp(ui: ReactElement, overrides: Partial<AppState> = {}) {
  const state: AppState = {
    mode: 'recorded', health: null, openCompany: vi.fn(), askAgent: vi.fn(), showTab: vi.fn(), agentPrefill: null,
    consoleAsk: null, ...overrides,
  };
  const wrapper = ({ children }: { children: ReactNode }) => <AppContext.Provider value={state}>{children}</AppContext.Provider>;
  return { ...render(ui, { wrapper }), state };
}
