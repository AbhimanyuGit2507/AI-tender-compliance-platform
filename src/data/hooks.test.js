import { describe, expect, it } from 'vitest';
import { nextAction, toTender } from './tender';

const base = { id: 't1', title: 'Road work', status: 'ready', summary: {} };

describe('toTender', () => {
  it('never invents values', () => {
    const t = toTender({ id: 't1', status: 'ready', summary: {} });
    expect(t.title).toBe('Untitled tender');
    expect(t.value).toBeNull();
    expect(t.closingAt).toBeNull();
    expect(t.stage).toBe('new');
  });
  it('hides reference numbers without digits', () => {
    expect(toTender({ ...base, reference_no: 'Number' }).refNo).toBeNull();
    expect(toTender({ ...base, reference_no: 'NIT/12/2026' }).refNo).toBe('NIT/12/2026');
  });
  it('processing and failed states', () => {
    expect(toTender({ ...base, status: 'processing' }).processing).toBe(true);
    expect(toTender({ ...base, status: 'error', summary: { error: 'Scanned copy' } })).toMatchObject({ failed: true, failureReason: 'Scanned copy' });
    expect(toTender({ ...base, status: 'invalid_document', summary: { reason: 'Not a tender' } }).failed).toBe(true);
  });
  it('uses server unlocked_stages when present', () => {
    expect(toTender({ ...base, unlocked_stages: ['read', 'eligibility'] }).unlocked).toEqual(['read', 'eligibility']);
  });
});

describe('nextAction', () => {
  const t = (over) => toTender({ ...base, ...over });
  it('does not sell a check when the read found no condition', () => {
    expect(nextAction(t({ unlocked_stages: ['read'], requirements_count: 0 }))).toBeNull();
    expect(nextAction(t({ unlocked_stages: ['read', 'bid_file'], requirements_count: 0 })).key).toBe('download');
    expect(nextAction(t({ unlocked_stages: ['read', 'eligibility'], requirements_count: 0 })).key).toBe('bid_file');
  });
  it('follows the paid stages in order', () => {
    expect(nextAction(t({ status: 'processing' })).key).toBe('wait');
    expect(nextAction(t({ status: 'error' })).key).toBe('reupload');
    expect(nextAction(t({ unlocked_stages: ['read'] })).key).toBe('eligibility');
    expect(nextAction(t({ unlocked_stages: ['read', 'eligibility'] })).key).toBe('bid_file');
    expect(nextAction(t({ unlocked_stages: ['read', 'eligibility', 'bid_file'] })).key).toBe('download');
  });
});
