import { describe, expect, it } from 'vitest';
import { fmt } from '@/lib/format';

describe('fmt.count', () => {
  it.each([
    [0, 'fact', undefined, '0 facts'],
    [1, 'fact', undefined, '1 fact'],
    [2, 'fact', undefined, '2 facts'],
    [1234, 'paid invoice', undefined, '1,234 paid invoices'],
    [1, 'company', 'companies', '1 company'],
    [69, 'company', 'companies', '69 companies'],
  ] as [number, string, string | undefined, string][])('words %i with "%s"', (n, one, many, text) => {
    expect(fmt.count(n, one, many)).toBe(text);
  });
});

describe('fmt.word', () => {
  it.each([
    [1, 'is', 'are', 'is'],
    [0, 'is', 'are', 'are'],
    [2, 'is', 'are', 'are'],
    [1, 'second', undefined, 'second'],
    [20, 'second', undefined, 'seconds'],
  ] as [number, string, string | undefined, string][])('words %i as "%s" or "%s"', (n, one, many, word) => {
    expect(fmt.word(n, one, many)).toBe(word);
  });
});
