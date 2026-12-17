import { describe, expect, it } from 'vitest';
import { waitNote } from './TenderPage';

describe('waitNote', () => {
  it('gets more candid as the read takes longer', () => {
    expect(waitNote(30)).toMatch(/1–3 minutes/);
    expect(waitNote(240)).toMatch(/Taking longer than usual/);
    expect(waitNote(900)).toMatch(/come back/);
  });
});
