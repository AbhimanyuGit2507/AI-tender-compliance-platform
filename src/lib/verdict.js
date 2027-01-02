// Small rules for showing the eligibility decision, corrigendum changes and details to confirm.
import { formatDate, formatINRShort } from './format';
import { tx } from './i18n';
import { fyLabel } from '../screens/company/shared';

const MISSING = {
  year: 'financial year',
  name: 'name',
  client: 'client',
  value_inr: 'amount',
  completion_date: 'completion date',
  valid_until: 'expiry date',
  issued_on: 'date of issue',
  msme_category: 'category',
  activity: 'main activity',
  number: 'number',
};

export const missingText = (keys = []) => keys.map((k) => MISSING[k] || k).join(', ');

/** One line for a detail read from a paper. */
export function factSummary(fact) {
  const f = fact.fields || {};
  const money = f.value_inr ? formatINRShort(f.value_inr) : null;
  switch (fact.type) {
    case 'turnover': return [f.year ? fyLabel(f.year) : null, money].filter(Boolean).join(': ');
    case 'work': return [f.name, f.client, money, f.completion_date ? formatDate(f.completion_date) : f.completion_year].filter(Boolean).join(' · ');
    case 'certificate': return [f.name, f.valid_until ? tx('valid till {date}', { date: formatDate(f.valid_until) }) : null].filter(Boolean).join(' · ');
    case 'amount': return [money, f.issued_on ? tx('issued {date}', { date: formatDate(f.issued_on) }) : null].filter(Boolean).join(' · ');
    default: return [f.number, f.msme_category, f.activity].filter(Boolean).join(' · ');
  }
}

/** One tap is enough only when the user has nothing left to fill in. */
export const readyToConfirm = (fact) => !(fact.missing || []).length;

/** Failures and missing papers first, then the clauses that look quick to confirm together, then the rest. */
export function quickTogether(path = []) {
  const rank = (p) => (p.status === 'NON_COMPLIANT' ? 0 : p.status === 'MISSING' ? 1 : p.reading?.quick ? 2 : 3);
  return path.map((p, i) => [rank(p), i, p]).sort((a, b) => a[0] - b[0] || a[1] - b[1]).map(([, , p]) => p);
}

/** Rows already shown in the path are not listed twice. */
export function withoutPath(groups, path = []) {
  const shown = new Set(path.map((p) => p.requirement_id));
  return Object.fromEntries(Object.entries(groups).map(([k, list]) => [
    k, k === 'met' || k === 'na' ? list : list.filter((i) => !shown.has(i.requirement_id)),
  ]));
}
