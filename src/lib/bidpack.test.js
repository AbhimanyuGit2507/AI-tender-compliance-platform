import { describe, expect, it } from 'vitest';
import { cleanRate, findPaper, itemStatus, pasteRates, rateAtPercent } from './bidpack';

describe('rates', () => {
  it('reads rates the way people type them and refuses the rest', () => {
    expect(['1,250.50', '₹ 80', 'Rs. 80/-', '', '12.'].map(cleanRate)).toEqual(['1250.50', '80', '80', '', '12.']);
    expect(['abc', '-5', '1.2.3'].map(cleanRate)).toEqual([null, null, null]);
  });
  it('pastes an Excel column downwards from the chosen row', () => {
    expect(pasteRates('10\t99\r\nx\r\n1,200\r\n40\r\n', ['a', 'b', 'c', 'd'], 1)).toEqual({ b: '10', d: '1200' });
  });
  it('changes a rate by a percentage to the exact paisa', () => {
    expect(rateAtPercent(1000.1, -5)).toBe('950.10');
    expect(rateAtPercent(200, 7.5)).toBe('215.00');
    expect(rateAtPercent(null, 5)).toBeNull();
    expect(rateAtPercent(100, -100)).toBeNull();
  });
});

describe('findPaper', () => {
  const docs = [{ doc_type: 'gst_cert', created_at: '2026-01-01', id: 1 }, { doc_type: 'gst_cert', created_at: '2026-06-01', id: 2 }];
  it('matches by kind of paper, newest first', () => {
    expect(findPaper('GST Registration Certificate', docs).doc.id).toBe(2);
  });
  it('never ticks one registration with another', () => {
    expect(findPaper('EPF registration certificate', docs)).toEqual({ known: true, doc: null });
  });
  it('says when a paper is not one we keep', () => {
    expect(findPaper('Affidavit on stamp paper', docs)).toEqual({ known: false, doc: null });
  });
});

it('never calls an unsigned draft done', () => {
  const base = { files: [], blank_count: 0, has_document: true };
  expect(itemStatus({ ...base, state: 'ready' }).label).toBe('Ready to sign');
  expect(itemStatus({ ...base, state: 'ready', signed_off: true }).label).toBe('Done');
  expect(itemStatus({ ...base, state: 'check_need' }).label).toBe('Check if needed');
  expect(itemStatus({ ...base, state: 'needs_other', who: 'your CA' }).label).toBe('Needs your CA');
});
