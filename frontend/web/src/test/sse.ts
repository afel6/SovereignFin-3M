/** One server-sent event as the server writes it: a string `data` goes out as it is, any other value as its JSON. */
export const frame = (event: string, data: unknown): string =>
  `event: ${event}\ndata: ${typeof data === 'string' ? data : JSON.stringify(data)}\n\n`;
