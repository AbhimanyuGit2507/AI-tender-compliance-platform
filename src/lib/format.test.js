import { describe, expect, it } from 'vitest';
import { closingInfo, formatCredits, formatDateTime, formatINR, formatINRShort, formatStamp, parseINR, pluralize } from './format';

describe('formatINR', () => {
  it('uses Indian grouping', () => expect(formatINR(4850000)).toBe('₹48,50,000'));
  it('returns null for missing values', () => {
    expect(formatINR(null)).toBeNull();
    expect(formatINR('abc')).toBeNull();
  });
});

describe('formatINRShort', () => {
  it('lakh and crore', () => {
    expect(formatINRShort(485000)).toBe('₹4.85 L');
    expect(formatINRShort(486000000)).toBe('₹48.6 Cr');
    expect(formatINRShort(10000000)).toBe('₹1 Cr');
  });
  it('full digits under 1 lakh', () => expect(formatINRShort(99999)).toBe('₹99,999'));
});

describe('parseINR', () => {
  it.each([
    ['4,85,000', 485000],
    ['4.85 L', 485000],
    ['48.5 lakh', 4850000],
    ['4.85 cr', 48500000],
    ['₹ 1.2 Crore', 12000000],
    ['250k', 250000],
    ['48500000', 48500000],
  ])('%s', (input, expected) => expect(parseINR(input)).toBe(expected));
  it('rejects junk', () => {
    expect(parseINR('')).toBeNull();
    expect(parseINR('abc')).toBeNull();
    expect(parseINR('4.8.5')).toBeNull();
  });
});

describe('closingInfo', () => {
  const now = Date.parse('2026-12-15T06:00:00Z'); // 11:30 am IST
  it('unknown date', () => expect(closingInfo(null, now).tone).toBe('none'));
  it('closed', () => expect(closingInfo('2026-12-13T06:00:00Z', now)).toMatchObject({ tone: 'closed', label: 'Closed 2 days ago' }));
  it('today in IST', () => expect(closingInfo('2026-12-15T09:30:00Z', now)).toMatchObject({ tone: 'soon', label: 'Closes today at 3:00 pm' }));
  it('soon and calm', () => {
    expect(closingInfo('2026-12-17T06:00:00Z', now)).toMatchObject({ tone: 'soon', days: 2 });
    expect(closingInfo('2026-12-30T06:00:00Z', now)).toMatchObject({ tone: 'calm', days: 15 });
  });
});

describe('words', () => {
  it('credits and plurals', () => {
    expect(formatCredits(1)).toBe('1 credit');
    expect(formatCredits(1500)).toBe('1,500 credits');
    expect(pluralize(1, 'tender')).toBe('1 tender');
    expect(pluralize(3, 'tender')).toBe('3 tenders');
  });
});

describe('times with and without a zone', () => {
  const now = Date.parse('2026-12-15T06:00:00Z'); // 11:30 am in India
  it('a 3 pm deadline is 3 pm on every device', () => {
    expect(closingInfo('2026-12-15T15:00:00+05:30', now).label).toBe('Closes today at 3:00 pm');
    expect(formatDateTime('2026-12-15T15:00:00')).toBe('15 Dec, 3:00 pm');
  });
  it('only a date: open the whole day, and no time is made up', () => {
    expect(closingInfo('2026-12-15', now)).toMatchObject({ label: 'Closes today', tone: 'soon', when: '15 Dec 2026' });
    expect(closingInfo('2026-12-14', now).tone).toBe('closed');
    expect(closingInfo('2026-12-16', now).label).toBe('Closes in 1 day');
  });
  it('days are counted by the calendar', () => {
    expect(closingInfo('2026-12-16T09:00:00+05:30', now).days).toBe(1);
  });
  it('our own records are UTC', () => expect(formatStamp('2026-12-15T09:30:00')).toBe('15 Dec, 3:00 pm'));
});
