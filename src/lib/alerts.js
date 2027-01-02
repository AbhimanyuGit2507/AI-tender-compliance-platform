// Tender alerts: the filters an alert holds (backend/app/services/alerts.py) and how they read in words.
import { msg, tx } from './i18n';
import { formatINR, formatINRShort, parseINR, titleCaseSlug } from './format';

export const STATES = [
  'andaman-and-nicobar-islands', 'andhra-pradesh', 'arunachal-pradesh', 'assam', 'bihar', 'chandigarh',
  'chhattisgarh', 'dadra-and-nagar-haveli-and-daman-and-diu', 'delhi', 'goa', 'gujarat', 'haryana',
  'himachal-pradesh', 'jammu-and-kashmir', 'jharkhand', 'karnataka', 'kerala', 'ladakh', 'lakshadweep',
  'madhya-pradesh', 'maharashtra', 'manipur', 'meghalaya', 'mizoram', 'nagaland', 'odisha', 'puducherry',
  'punjab', 'rajasthan', 'sikkim', 'tamil-nadu', 'telangana', 'tripura', 'uttar-pradesh', 'uttarakhand',
  'west-bengal',
];

export const TYPES = [['', msg('All types')], ['works', msg('Works')], ['goods', msg('Goods')], ['services', msg('Services')], ['consultancy', msg('Consultancy')]];
export const FREQUENCIES = [['twice', msg('Morning and afternoon')], ['daily', msg('Every morning')], ['weekly', msg('Mondays')]];

export const list = (text) => String(text || '').split(',').map((w) => w.trim()).filter(Boolean);

/** Saved filters -> what the form shows. A search saved from Find becomes the first of the words. */
export function toForm(alert) {
  const f = alert?.filters || {};
  const [min = '', max = ''] = (f.value || '').split('-');
  const [state = '', also = '', third = ''] = [f.state, ...list(f.more_states)];
  return {
    name: alert?.name || '',
    words: [f.q, ...list(f.words)].filter(Boolean).join(', '),
    not_words: f.not_words || '',
    state, also, third,
    not_states: f.not_states || '',
    category: f.category ?? '',
    // Every digit: a short form is rounded, and saving would change the alert.
    min: min ? formatINR(Number(min)) : '', max: max ? formatINR(Number(max)) : '',
    emd_max: f.emd_max ? formatINR(Number(f.emd_max)) : '',
    emd_free: f.emd_free === '1',
    fit: f.fit === '1',
    dept: f.dept || '', closing: f.closing || '',
    frequency: alert?.frequency || 'daily',
    email_digest: alert?.email_digest ?? true,
    whatsapp: alert?.whatsapp ?? false,
  };
}

/** The form -> filters, or { error } naming the field whose amount cannot be read. */
export function toFilters(v) {
  const money = {};
  for (const k of ['min', 'max', 'emd_max']) {
    const n = parseINR(v[k]);
    if (String(v[k]).trim() && n === null) return { error: k };
    money[k] = n === null ? '' : String(Math.round(n));
  }
  if (money.min && money.max && Number(money.min) > Number(money.max)) return { error: 'max' };
  const states = [...new Set([v.state, v.also, v.third].filter(Boolean))];
  const f = {
    words: list(v.words).join(', '), not_words: list(v.not_words).join(', '),
    state: states[0], more_states: states.slice(1).join(', '), not_states: v.not_states,
    category: v.category, value: money.min || money.max ? `${money.min}-${money.max}` : '',
    emd_max: money.emd_max, emd_free: v.emd_free ? '1' : '', fit: v.fit ? '1' : '', dept: v.dept, closing: v.closing,
  };
  return { filters: Object.fromEntries(Object.entries(f).filter(([, x]) => x)) };
}

/** What an alert looks for, as short parts: "road, culvert", "Maharashtra, Goa", "₹50 L to ₹2 Cr". */
export function describe(filters) {
  const f = filters || {};
  const [min, max] = (f.value || '').split('-');
  const range = min && max ? tx('{min} to {max}', { min: formatINRShort(Number(min)), max: formatINRShort(Number(max)) })
    : max ? tx('up to {max}', { max: formatINRShort(Number(max)) }) : min ? tx('above {min}', { min: formatINRShort(Number(min)) }) : '';
  const type = f.category && TYPES.find(([k]) => k === f.category);
  return [
    [f.q, ...list(f.words)].filter(Boolean).join(', '),
    type && tx(type[1]),
    [f.state, ...list(f.more_states)].filter(Boolean).map(titleCaseSlug).join(', '),
    range,
    f.emd_free === '1' ? tx('no EMD') : f.emd_max ? tx('EMD up to {max}', { max: formatINRShort(Number(f.emd_max)) }) : '',
    f.fit === '1' ? tx('likely to qualify') : '',
    f.not_words ? tx('without {words}', { words: f.not_words }) : '',
  ].filter(Boolean);
}

/** The same search on the Find page, whose box takes web search words: `road -supply or "cement concrete" -supply`. */
export function toFind(filters) {
  const f = filters || {};
  const quote = (w) => (/\s/.test(w) ? `"${w.replace(/"/g, '')}"` : w);
  const without = list(f.not_words).map((w) => ` -${quote(w)}`).join('');
  const words = [f.q, ...list(f.words).map(quote)].filter(Boolean);
  const pick = Object.fromEntries(['state', 'category', 'closing', 'value', 'fit'].map((k) => [k, f[k] ?? '']));
  return { ...pick, q: (words.length ? words.map((w) => w + without).join(' or ') : without.trim()) };
}
