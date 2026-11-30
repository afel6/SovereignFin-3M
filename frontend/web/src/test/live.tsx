import { render } from '@testing-library/react';
import { App } from '@/app/App';
import { installFakeFetch, type FakeFetch } from '@/test/fakeFetch';
import type { HealthReply } from '@/lib/types';

export const OK: HealthReply = { status: 'ok', components: { llm: 'up', qdrant: 'up', postgres: 'up' } };

/** Renders the app and answers its health probe with `health`; returns the fake fetch for further calls. */
export async function renderLiveApp(health: HealthReply = OK): Promise<FakeFetch> {
  const fake = installFakeFetch();
  render(<App />);
  (await fake.call(0)).respond(200).body(health);
  return fake;
}

/** Renders the app with its health probe failing, so it runs on the recorded snapshot. */
export async function renderRecordedApp(): Promise<FakeFetch> {
  const fake = installFakeFetch();
  render(<App />);
  (await fake.call(0)).fail();
  return fake;
}
