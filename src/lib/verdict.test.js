import { describe, expect, it } from 'vitest';
import { bidFileStale, factSummary, missingText, readyToConfirm, withoutPath } from './verdict';

describe('details to confirm', () => {
  it('never offers one tap while something is missing', () => {
    expect(readyToConfirm({ missing: ['completion_date'] })).toBe(false);
    expect(readyToConfirm({ missing: [] })).toBe(true);
    expect(missingText(['completion_date', 'client'])).toBe('completion date, client');
  });
  it('shows only what was read', () => {
    expect(factSummary({ type: 'turnover', fields: { year: 2025, value_inr: 48500000 } })).toBe('2024-25: ₹4.85 Cr');
    expect(factSummary({ type: 'work', fields: { name: 'Road', client: null, value_inr: null } })).toBe('Road');
  });
});

describe('eligibility lists', () => {
  it('does not repeat a condition already in the path', () => {
    const g = withoutPath({ gap: [{ requirement_id: 'a' }, { requirement_id: 'b' }], met: [{ requirement_id: 'a' }] }, [{ requirement_id: 'a' }]);
    expect(g.gap.map((i) => i.requirement_id)).toEqual(['b']);
    expect(g.met).toHaveLength(1);
  });
});

describe('bid file after a corrigendum', () => {
  const stale = { since: '2026-12-10T10:00:00' };
  it('is out of date until a newer file is made', () => {
    expect(bidFileStale(stale, [{ created_at: '2026-12-09T10:00:00' }])).toBe(true);
    expect(bidFileStale(stale, [{ created_at: '2026-12-09T10:00:00' }, { created_at: '2026-12-11T10:00:00' }])).toBe(false);
    expect(bidFileStale(undefined, [{ created_at: '2026-12-09T10:00:00' }])).toBe(false);
    expect(bidFileStale(stale, [])).toBe(false);
  });
});
