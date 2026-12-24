// What a paid action will cost before the click. Mirrors the server rules in backend/app/services/credits.py:
// each tender stage is paid once (re-runs free), the first read each IST day is free, failures are refunded.

/**
 * @param {'read'|'eligibility'|'bid_file'|'question'} key
 * @param {{ costs?: Record<string, number>, unlocked?: string[], dailyFree?: boolean }} ctx
 * @returns {{ credits: number|null, note: string, reason: 'paid'|'daily'|'charge' }}
 */
export function costState(key, { costs = {}, unlocked = [], dailyFree = false } = {}) {
  if (key !== 'question' && unlocked.includes(key)) return { credits: 0, note: 'Already paid', reason: 'paid' };
  if (key === 'read' && dailyFree) return { credits: 0, note: 'Daily free read', reason: 'daily' };
  const credits = typeof costs[key] === 'number' ? costs[key] : null;
  return { credits, note: 'Refunded if it fails', reason: 'charge' };
}

/** "1 credit" / "25 credits": the unit is always spelled out, never "cr". */
export const creditsText = (n) => `${n} ${n === 1 ? 'credit' : 'credits'}`;

/** "25 credits, refunded if it fails" · "Already paid" · "Daily free read" */
export const costText = (c) => {
  if (c?.reason !== 'charge' || c.credits == null) return c?.note || '';
  return `${creditsText(c.credits)}, refunded if it fails`;
};

/** Paid/free state of one stage. Paid comes from the server's unlocked_stages, so it matches the paywall. */
export function stageState(key, t, { costs = {}, dailyFree = false } = {}) {
  if (key === 'estimate') return { done: true, text: 'Free' };
  if (key === 'read' && t.processing) return { done: false, text: 'Reading now' };
  if (key === 'read' && t.needsLanguage) return { done: false, text: 'Waiting for you' };
  if (key === 'read' && t.failed) return { done: false, text: 'Not read' };
  if (t.unlocked.includes(key)) {
    const b = t.stageBilling?.[key];
    if (b?.daily_free) return { done: true, text: 'Free daily read, re-run free' };
    return { done: true, text: b?.credits > 0 ? `Paid ${creditsText(b.credits)}, re-run free` : 'Paid, re-run free' };
  }
  // A tender with extracted content has been read, whatever the ledger shows (e.g. an import or an older account).
  if (key === 'read' && t.requirementsCount > 0) return { done: true, text: 'Done' };
  if (key === 'read' && dailyFree) return { done: false, text: 'Free daily read available' };
  return { done: false, text: typeof costs[key] === 'number' ? `Unlock for ${creditsText(costs[key])}` : 'Locked' };
}
