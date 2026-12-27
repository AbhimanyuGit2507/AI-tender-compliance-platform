// The app's own words in the user's language. English text is the key: a line without a translation stays English.
// Only the signed-in screens are translated (see AppLanguage). English users load nothing extra.
import { Fragment, createElement } from 'react';

export const APP_LANGUAGES = [
  { code: 'en', native: 'English' },
  { code: 'hi', native: 'हिन्दी' },
  { code: 'mr', native: 'मराठी' },
  { code: 'gu', native: 'ગુજરાતી' },
];
const FILES = {
  hi: () => import('./messages/hi.json'),
  mr: () => import('./messages/mr.json'),
  gu: () => import('./messages/gu.json'),
};
const KEY = 'bidbharo_app_lang';
const listeners = new Set();
const loading = {};
let texts = null;

/** The language chosen on this device. */
export function appLanguage() {
  try {
    const saved = localStorage.getItem(KEY);
    return saved && Object.hasOwn(FILES, saved) ? saved : 'en';
  } catch { return 'en'; }
}

export function setAppLanguage(code) {
  try { localStorage.setItem(KEY, code); } catch { /* storage is off: nothing to remember it in */ }
  listeners.forEach((fn) => fn());
}

export function onAppLanguage(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

/** The texts of a language, loaded once. Without a connection the app stays in English. */
export function loadTexts(code) {
  loading[code] ??= FILES[code]().then((m) => m.default, () => null);
  return loading[code];
}

/** Which texts tx() uses from now on; null is English. */
export function speak(next) {
  texts = next;
}

/** False while a chosen language could not be loaded, and in English. */
export const isSpeaking = () => texts !== null;

/** Marks a text that is translated later, where it is shown: `tx(label)`. */
export const msg = (text) => text;

/**
 * `tx('{done} of {all} done', { done, all })`. Values are put in after translation; one that is an element
 * (a link, bold text) makes the result an element too.
 */
export function tx(text, values) {
  const said = (texts && Object.hasOwn(texts, text) && texts[text]) || text;
  if (!values) return said;
  const parts = said.split(/\{(\w+)\}/).map((part, i) => (i % 2 ? values[part] : part));
  return parts.some((p) => p !== null && typeof p === 'object') ? createElement(Fragment, null, ...parts) : parts.map((p) => p ?? '').join('');
}

const COUNT = {
  credit: [msg('{n} credit'), msg('{n} credits')],
  tender: [msg('{n} tender'), msg('{n} tenders')],
  day: [msg('{n} day'), msg('{n} days')],
  guarantee: [msg('{n} guarantee'), msg('{n} guarantees')],
  paper: [msg('{n} paper'), msg('{n} papers')],
  blank: [msg('{n} blank'), msg('{n} blanks')],
  item: [msg('{n} item'), msg('{n} items')],
  rate: [msg('{n} rate'), msg('{n} rates')],
  change: [msg('{n} change'), msg('{n} changes')],
  note: [msg('{n} note'), msg('{n} notes')],
  point: [msg('{n} point'), msg('{n} points')],
  place: [msg('{n} place'), msg('{n} places')],
  check: [msg('{n} check'), msg('{n} checks')],
  detail: [msg('{n} detail'), msg('{n} details')],
};
const grouped = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 0 });

/** "1 tender" / "1,200 tenders" in the user's language. */
export function txCount(n, unit) {
  const v = Number(n) || 0;
  return tx(COUNT[unit][v === 1 ? 0 : 1], { n: grouped.format(v) });
}

export const txCredits = (n) => txCount(n, 'credit');
