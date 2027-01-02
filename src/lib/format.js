// Formatting helpers. Money in Indian grouping, dates in IST. See UX_SPEC §4.

import { tx, txCount } from './i18n';

const IST = 'Asia/Kolkata';
const inrFull = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 });

/** ₹4,85,000 */
export function formatINR(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return null;
  return `₹${inrFull.format(Math.round(Number(value)))}`;
}

/** ₹4.85 L, ₹48.6 Cr; full digits below 1 lakh. */
export function formatINRShort(value) {
  if (value === null || value === undefined || Number.isNaN(Number(value))) return null;
  const n = Number(value);
  const abs = Math.abs(n);
  if (abs >= 99.95e5) return `₹${trim(n / 1e7)} Cr`; // from here on lakhs would round to "100 L"
  if (abs >= 1e5) return `₹${trim(n / 1e5)} L`;
  return formatINR(n);
}

function trim(n) {
  const fixed = n >= 100 ? n.toFixed(0) : n >= 10 ? n.toFixed(1) : n.toFixed(2);
  return fixed.replace(/\.0+$/, '').replace(/(\.\d*[1-9])0+$/, '$1');
}

export function formatCredits(n) {
  const v = Number(n) || 0;
  return `${inrFull.format(v)} ${v === 1 ? 'credit' : 'credits'}`;
}

const HAS_ZONE = /(Z|[+-]\d\d:?\d\d)$/i;
const NO_TIME = /^\d{4}-\d\d-\d\d(T00:00(:00(\.0+)?)?)?$/;

/** A time without a zone is Indian time (tender dates, expiry dates), whatever the phone or laptop is set to. */
function toDate(value, zone = '+05:30') {
  if (!value) return null;
  const s = NO_TIME.test(value) ? `${value.slice(0, 10)}T00:00:00+05:30` : value;
  const d = value instanceof Date ? value : new Date(typeof s === 'string' && /\dT\d\d:/.test(s) && !HAS_ZONE.test(s) ? `${s}${zone}` : s);
  return Number.isNaN(d.getTime()) ? null : d;
}

/** Our own records (created, sent, compiled) come from the server in UTC without a zone. */
export function formatStamp(value) {
  return formatDateTime(toDate(value, 'Z'));
}

/** "14 Dec, 3:00 pm" (IST); just the date when no time is known */
export function formatDateTime(value) {
  if (NO_TIME.test(value)) return formatDate(value);
  const d = toDate(value);
  if (!d) return null;
  const date = d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', timeZone: IST });
  const time = d.toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', hour12: true, timeZone: IST }).toLowerCase();
  return `${date}, ${time}`;
}

/** "03/01/2026 (16.00 Hrs)" as "2026-01-03T16:00:00": the day comes first in Indian notices. Anything else stays null. */
export function noticeDate(text) {
  const m = /^\s*(\d{1,2})[/.-](\d{1,2})[/.-](20\d{2})(?:[\s,(]*(?:at\s*)?(\d{1,2})[.:](\d{2})\s*(?:hrs?\.?|hours?)?[\s)]*)?$/i.exec(text || '');
  if (!m || +m[1] < 1 || +m[1] > 31 || +m[2] < 1 || +m[2] > 12 || +(m[4] || 0) > 23 || +(m[5] || 0) > 59) return null;
  const two = (n) => String(n).padStart(2, '0');
  return `${m[3]}-${two(m[2])}-${two(m[1])}T${two(m[4] || 0)}:${m[5] || '00'}:00`;
}

/** Years as people say them: 0.12 is 45 days, 0.5 is 6 months. The server keeps two decimals, so days are rounded to 5. */
export function periodOf(years) {
  if (years >= 1 && Math.abs(years * 4 - Math.round(years * 4)) < 0.01) return { unit: 'year', n: years };
  const months = years * 12;
  if (Math.round(months) >= 1 && Math.abs(months - Math.round(months)) <= 0.13) return { unit: 'month', n: Math.round(months) };
  if (years < 1) return { unit: 'day', n: Math.max(1, Math.round((years * 365) / 5) * 5) };
  return { unit: 'year', n: Math.round(years * 100) / 100 };
}

/** "14 Dec 2026" */
export function formatDate(value) {
  const d = toDate(value);
  if (!d) return null;
  return d.toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric', timeZone: IST });
}

export function formatRelative(value) {
  const d = toDate(value, 'Z');
  if (!d) return null;
  const mins = Math.round((Date.now() - d.getTime()) / 60000);
  if (mins < 1) return 'just now';
  if (mins < 60) return `${mins} min ago`;
  const hrs = Math.round(mins / 60);
  if (hrs < 24) return `${hrs} h ago`;
  const days = Math.round(hrs / 24);
  if (days < 30) return `${days} day${days === 1 ? '' : 's'} ago`;
  return formatDate(d);
}

const DAY = 86400000;
const indianDay = (ms) => Math.floor((ms + 5.5 * 3600000) / DAY);

/**
 * Closing info for a deadline.
 * tone: 'none' (unknown) | 'calm' | 'soon' (≤3 days) | 'closed'
 */
export function closingInfo(value, now = Date.now()) {
  const d = toDate(value);
  if (!d) return { label: tx('Closing date not found'), tone: 'none', days: null, when: null };
  const dateOnly = NO_TIME.test(value);
  const end = dateOnly ? d.getTime() + DAY - 1000 : d.getTime(); // only a date: open the whole of that day
  const when = formatDateTime(value);
  if (end < now) {
    const ago = indianDay(now) - indianDay(end);
    return { label: ago === 0 ? tx('Closed today') : tx('Closed {days} ago', { days: txCount(ago, 'day') }), tone: 'closed', days: -ago, when };
  }
  const days = indianDay(end) - indianDay(now);
  if (days === 0) {
    const time = d.toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', hour12: true, timeZone: IST }).toLowerCase();
    return { label: dateOnly ? tx('Closes today') : tx('Closes today at {time}', { time }), tone: 'soon', days: 0, when };
  }
  return { label: tx('Closes in {days}', { days: txCount(days, 'day') }), tone: days <= 3 ? 'soon' : 'calm', days, when };
}

export function titleCaseSlug(slug) {
  return (slug || '')
    .split(/[-_]/)
    .filter(Boolean)
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(' ');
}

export function pluralize(n, one, many = `${one}s`) {
  return `${n} ${n === 1 ? one : many}`;
}

/** Parse a rupee amount typed by a user: "4,85,000", "4.85 L", "48.6 cr". Returns number or null. */
export function parseINR(input) {
  if (input === null || input === undefined) return null;
  const s = String(input).trim().toLowerCase().replace(/[₹,\s]/g, '');
  if (!s) return null;
  const m = s.match(/^(\d+(?:\.\d+)?)(cr|crore|crores|l|lakh|lakhs|lac|k)?$/);
  if (!m) return null;
  const n = parseFloat(m[1]);
  const unit = m[2] || '';
  const mult = unit.startsWith('cr') ? 1e7 : unit.startsWith('l') ? 1e5 : unit === 'k' ? 1e3 : 1;
  return Math.round(n * mult * 100) / 100; // to the paisa: 4.85 * 1e5 is 484999.99999999994 in floating point
}
