// Small rules for showing the eligibility decision, corrigendum changes and details to confirm.
import { formatDate, formatINRShort } from './format';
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
    case 'certificate': return [f.name, f.valid_until ? `valid till ${formatDate(f.valid_until)}` : null].filter(Boolean).join(' · ');
    case 'amount': return [money, f.issued_on ? `issued ${formatDate(f.issued_on)}` : null].filter(Boolean).join(' · ');
    default: return [f.number, f.msme_category, f.activity].filter(Boolean).join(' · ');
  }
}

/** One tap is enough only when the user has nothing left to fill in. */
export const readyToConfirm = (fact) => !(fact.missing || []).length;

/** Rows already shown in the path are not listed twice. */
export function withoutPath(groups, path = []) {
  const shown = new Set(path.map((p) => p.requirement_id));
  return Object.fromEntries(Object.entries(groups).map(([k, list]) => [
    k, k === 'met' || k === 'na' ? list : list.filter((i) => !shown.has(i.requirement_id)),
  ]));
}

/** A bid file is out of date when a corrigendum was accepted after the newest file was made. */
export function bidFileStale(stale, docs = []) {
  if (!stale?.since || !docs.length) return false;
  const time = (v) => new Date(/Z|[+-]\d\d:\d\d$/.test(v) ? v : `${v}Z`).getTime();
  return Math.max(...docs.map((d) => time(d.created_at))) < time(stale.since);
}
