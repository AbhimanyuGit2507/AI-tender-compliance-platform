import { describe, expect, it } from 'vitest';
import { bucketOf, groupItems, isDisqualifier, parseInrDisplay, shortfallInr } from './eligibility';
import { citeLabel } from './citations';

describe('eligibility buckets', () => {
  it('maps every status to one decision bucket', () => {
    expect(bucketOf('NON_COMPLIANT')).toBe('gap');
    expect(bucketOf('MISSING')).toBe('missing');
    expect(['UNVERIFIED', 'NEEDS_REVIEW', 'CONFLICTING'].map(bucketOf)).toEqual(['check', 'check', 'check']);
    expect(bucketOf('EXEMPTION_AVAILABLE')).toBe('met');
    expect(bucketOf('SUPERSEDED')).toBe('na');
    expect(bucketOf('SOMETHING_NEW')).toBe('check');
  });
  it('groups with mandatory first', () => {
    const g = groupItems([
      { id: 1, status: 'NON_COMPLIANT', requirement: { is_mandatory: false } },
      { id: 2, status: 'NON_COMPLIANT', requirement: { is_mandatory: true } },
      { id: 3, status: 'COMPLIANT' },
    ]);
    expect(g.gap.map((i) => i.id)).toEqual([2, 1]);
    expect(g.met).toHaveLength(1);
    expect(g.na).toEqual([]);
  });
  it('mandatory gaps are disqualifiers', () => {
    expect(isDisqualifier({ status: 'NON_COMPLIANT', requirement: { is_mandatory: true } })).toBe(true);
    expect(isDisqualifier({ status: 'NON_COMPLIANT', requirement: { is_mandatory: false } })).toBe(false);
    expect(isDisqualifier({ status: 'MISSING', requirement: { is_mandatory: true } })).toBe(false);
  });
  it('computes rupee shortfall only when both sides are amounts', () => {
    expect(parseInrDisplay('Avg: ₹3.20 Cr')).toBe(3.2e7);
    expect(parseInrDisplay('₹45.5 L')).toBe(4.55e6);
    expect(parseInrDisplay('Turnover Not Set')).toBeNull();
    expect(shortfallInr({ requirement: { numeric_value: 5e7 }, company_value_display: 'Avg: ₹3.20 Cr' })).toBeCloseTo(1.8e7);
    expect(shortfallInr({ requirement: { numeric_value: 5e7 }, company_value_display: '₹6 Cr' })).toBeNull();
    expect(shortfallInr({ requirement: { numeric_value: 3 }, company_value_display: '₹1 Cr' })).toBeNull();
  });
});

describe('citation labels', () => {
  it('shows page and clause only for verified quotes', () => {
    expect(citeLabel({ page: 14, clause: '3.2', status: 'verified' })).toMatchObject({ label: 'p. 14 · Cl. 3.2', page: 14, trusted: true });
    expect(citeLabel({ page: 9, clause: 'Clause 4.1', status: 'relocated' }).label).toBe('p. 9 · Clause 4.1');
  });
  it('never shows a page for unverified or legacy citations', () => {
    const u = citeLabel({ page: 14, clause: '3.2', snippet: 'x', status: 'unverified' });
    expect(u).toMatchObject({ label: 'Cl. 3.2 · not found word-for-word', page: null, trusted: false });
    expect(u.warning).toBeTruthy();
    expect(citeLabel({ page: 5, clause: '7', status: null })).toMatchObject({ label: 'Cl. 7 · page not checked', page: null });
  });
  it('renders nothing when there is nothing to cite', () => {
    expect(citeLabel({})).toBeNull();
    expect(citeLabel({ status: 'verified' })).toBeNull();
  });
});
