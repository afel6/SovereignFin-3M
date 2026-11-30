// Puts the page at another address for one test: vitest's jsdom environment exposes its JSDOM instance.
type Dom = { reconfigure: (options: { url: string }) => void };

/** Runs `body` with the page at `url`, then puts the page back at its own address. */
export async function atUrl<T>(url: string, body: () => Promise<T> | T): Promise<T> {
  const dom = (globalThis as unknown as { jsdom: Dom }).jsdom;
  const before = window.location.href;
  dom.reconfigure({ url });
  try {
    return await body();
  } finally {
    dom.reconfigure({ url: before });
  }
}
