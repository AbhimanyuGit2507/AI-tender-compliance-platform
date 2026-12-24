import { describe, expect, it } from 'vitest';
import { buildResumeUrl, parseResume, stageToAction } from './resume';

describe('resume after 402', () => {
  it('round-trips a tender path', () =>
    expect(parseResume(new URL('http://x' + buildResumeUrl('/tenders/abc/eligibility', 'eligibility')).search))
      .toEqual({ next: '/tenders/abc/eligibility', action: 'eligibility' }));
  it('builds the billing url', () =>
    expect(buildResumeUrl('/tenders/abc/overview', 'read')).toBe('/billing?next=%2Ftenders%2Fabc%2Foverview&action=read'));
  it('rejects external next', () => expect(parseResume('?next=https%3A%2F%2Fevil.com&action=eligibility')).toBeNull());
  it('rejects protocol-relative', () => expect(parseResume('?next=%2F%2Fevil.com&action=read')).toBeNull());
  it('rejects a // inside a tender path', () => expect(parseResume('?next=%2Ftenders%2F%2Fevil.com&action=read')).toBeNull());
  it('rejects unknown actions and missing params', () => {
    expect(parseResume('?next=%2Ftenders%2Fabc&action=delete')).toBeNull();
    expect(parseResume('?action=read')).toBeNull();
    expect(parseResume('')).toBeNull();
  });
  it('maps server stage keys and product names to actions', () => {
    expect(stageToAction('stage2_eligibility')).toBe('eligibility');
    expect(stageToAction('stage3_compile')).toBe('bid_file');
    expect(stageToAction('stage1_screening')).toBe('read');
    expect(stageToAction('rag_query')).toBe('question');
    expect(stageToAction('language_read')).toBe('language');
    expect(stageToAction('bid_file')).toBe('bid_file');
    expect(stageToAction('mystery')).toBeNull();
  });
});
