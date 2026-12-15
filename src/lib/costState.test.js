import { describe, expect, it } from 'vitest';
import { costState, costText, stageState } from './costState';

const costs = { read: 15, eligibility: 25, bid_file: 60, question: 1 };

describe('costState', () => {
  it('uses the daily free read when available', () => {
    expect(costState('read', { costs, dailyFree: true })).toEqual({ credits: 0, note: 'Daily free read', reason: 'daily' });
  });
  it('charges the stage price, refunded if it fails', () => {
    expect(costText(costState('eligibility', { costs }))).toBe('25 credits, refunded if it fails');
    expect(costText(costState('read', { costs }))).toBe('15 credits, refunded if it fails');
  });
  it('re-runs of a paid stage are free', () => {
    expect(costText(costState('bid_file', { costs, unlocked: ['read', 'bid_file'] }))).toBe('Already paid');
  });
  it('paid beats the daily pass for a read already unlocked', () => {
    expect(costState('read', { costs, unlocked: ['read'], dailyFree: true }).reason).toBe('paid');
  });
  it('questions are charged every time', () => {
    expect(costText(costState('question', { costs, unlocked: ['read', 'eligibility', 'bid_file'] }))).toBe('1 credit, refunded if it fails');
  });
  it('the daily free read says so', () => {
    expect(costText(costState('read', { costs, dailyFree: true }))).toBe('Daily free read');
  });
  it('unknown cost stays unknown', () => {
    expect(costState('eligibility', {}).credits).toBeNull();
  });
});


describe('stage rail state', () => {
  const t = (unlocked, stageBilling = null) => ({ unlocked, stageBilling });
  it('shows paid amount and free re-run', () => {
    expect(stageState('eligibility', t(['read', 'eligibility'], { eligibility: { paid: true, credits: 25 } }), { costs }).text)
      .toBe('Paid 25 credits, re-run free');
  });
  it('shows a daily-free read', () => {
    expect(stageState('read', t(['read'], { read: { paid: true, credits: 0, daily_free: true } })).text).toBe('Free daily read, re-run free');
  });
  it('offers the daily free read or the unlock price', () => {
    expect(stageState('read', t([]), { costs, dailyFree: true }).text).toBe('Free daily read available');
    expect(stageState('bid_file', t(['read']), { costs }).text).toBe('Unlock for 60 credits');
  });
});
