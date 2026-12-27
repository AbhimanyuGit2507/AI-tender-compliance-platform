// Eligibility results grouped into decisions a contractor can act on.

import { msg } from './i18n';

export const BUCKETS = [
  { id: 'gap', title: msg('Real gaps'), hint: msg('You don’t meet these today. Mandatory ones can disqualify the bid.') },
  { id: 'missing', title: msg('Missing company paper'), hint: msg('Add the paper, then re-check. Re-checking is free.') },
  { id: 'check', title: msg('Check yourself'), hint: msg('We couldn’t decide these from the tender and your papers. Read the clause.') },
  { id: 'met', title: msg('Met'), hint: msg('Your company papers satisfy these.') },
  { id: 'na', title: msg('Terms, repeats and what doesn’t apply'), hint: msg('Terms for after the award, lines the tender repeats, and what doesn’t apply to you.') },
];

const BUCKET_OF = {
  NON_COMPLIANT: 'gap',
  MISSING: 'missing',
  UNVERIFIED: 'check',
  NEEDS_REVIEW: 'check',
  CONFLICTING: 'check',
  COMPLIANT: 'met',
  EXEMPTION_AVAILABLE: 'met',
  PREFERENCE_AVAILABLE: 'met',
  NOT_APPLICABLE: 'na',
  SUPERSEDED: 'na',
};

export const bucketOf = (status) => BUCKET_OF[status] || 'check';

/** Items by bucket id; mandatory first inside each bucket. */
export function groupItems(items = []) {
  const out = Object.fromEntries(BUCKETS.map((b) => [b.id, []]));
  for (const it of items) out[bucketOf(it.status)].push(it);
  for (const k of Object.keys(out)) {
    out[k].sort((a, b) => Number(Boolean(b.requirement?.is_mandatory)) - Number(Boolean(a.requirement?.is_mandatory)));
  }
  return out;
}

export const isDisqualifier = (item) => bucketOf(item.status) === 'gap' && item.requirement?.is_mandatory !== false;

/** Rupees from a display like "Avg: ₹3.20 Cr" or "₹45.5 L"; null when there is no amount. */
export function parseInrDisplay(s) {
  const m = /₹\s*([\d,]+(?:\.\d+)?)\s*(cr|crore|l|lakh)?/i.exec(String(s || ''));
  if (!m) return null;
  const n = Number(m[1].replace(/,/g, ''));
  const unit = (m[2] || '').toLowerCase();
  return n * (unit.startsWith('c') ? 1e7 : unit.startsWith('l') ? 1e5 : 1);
}

/** Rupee shortfall for a monetary gap ("need ₹5 Cr, have ₹3.2 Cr" -> 1.8e7); null when it can't be computed. */
export function shortfallInr(item) {
  const need = Number(item.requirement?.numeric_value);
  const have = parseInrDisplay(item.company_value_display);
  if (!(need >= 100000) || have == null || have >= need) return null;
  return need - have;
}
