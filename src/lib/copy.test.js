import { readFileSync, readdirSync, statSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const SRC = new URL('..', import.meta.url).pathname;
// Admin screens are owned by a separate workstream (Sprint S0); they get the same rule when that lands.
const SKIP = [/\/components\/admin\//, /\/pages\/Admin\.jsx$/, /\.test\.jsx?$/];

function files(dir) {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    if (statSync(p).isDirectory()) return files(p);
    return /\.(js|jsx)$/.test(n) && !SKIP.some((r) => r.test(p)) ? [p] : [];
  });
}

// "25 cr", "{n} cr", "(60 Cr)" as a credits unit. Rupee crores ("₹10 Cr", "4.85 cr") are money, not credits.
const CREDITS_CR = /(?<![₹\d.,])\d+\s?cr\b(?!ore)|\}\s?cr\b/i;

describe('"credits" copy rule', () => {
  it('never abbreviates credits to "cr"', () => {
    const hits = files(SRC).flatMap((f) =>
      readFileSync(f, 'utf8').split('\n')
        .map((line, i) => [line, i])
        .filter(([line]) => CREDITS_CR.test(line) && !line.includes('₹'))
        .map(([line, i]) => `${f.replace(SRC, '')}:${i + 1}: ${line.trim()}`));
    expect(hits).toEqual([]);
  });

  it('Landing and SignIn show the welcome offer; Landing drops the old hero line', () => {
    const landing = readFileSync(join(SRC, 'screens/public/Landing.jsx'), 'utf8');
    const signin = readFileSync(join(SRC, 'screens/public/SignIn.jsx'), 'utf8');
    expect(landing).toContain('WELCOME_COPY');
    expect(signin).toContain('WELCOME_COPY');
    expect(landing).not.toContain('before you spend a rupee');
  });
});
