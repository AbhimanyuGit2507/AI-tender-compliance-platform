// How long things take: wording, and a per-browser memory of usual durations for work the server cannot measure.

import { msg, tx } from './i18n';

/** 8 → "8 s", 75 → "1 min 15 s". `rough` rounds as an estimate should be: "2 min", "40 s". */
export function formatSpan(seconds, rough = false) {
  const sec = (n) => tx('{n} s', { n });
  const min = (n) => tx('{n} min', { n });
  let s = Math.max(0, Math.floor(Number(seconds) || 0));
  if (rough) {
    if (s >= 90) return min(Math.round(s / 60));
    s = s > 20 ? Math.ceil(s / 5) * 5 : Math.max(s, 1);
    return s >= 60 ? min(1) : sec(s);
  }
  if (s < 60) return sec(s);
  if (s < 3600) return s % 60 ? `${min(Math.floor(s / 60))} ${sec(s % 60)}` : min(s / 60);
  return `${tx('{n} h', { n: Math.floor(s / 3600) })} ${min(Math.floor((s % 3600) / 60))}`;
}

const USUAL = { eligibility: 12, bid_file: 60, final_check: 25, trial: 30, company_doc: 20, upload: 8, import: 5, letter: 5, download: 8, other: 15 };
const KEY = 'bb_usual_seconds';

function stored() {
  try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch { return {}; }
}

/** The middle of the last few durations seen in this browser, else a sensible start. */
export function usualSeconds(kind) {
  const seen = stored()[kind];
  if (!Array.isArray(seen) || !seen.length) return USUAL[kind] || USUAL.other;
  return [...seen].sort((a, b) => a - b)[Math.floor(seen.length / 2)];
}

export function learnSpan(kind, seconds) {
  if (!(seconds >= 1) || seconds > 1800) return;
  try {
    const all = stored();
    localStorage.setItem(KEY, JSON.stringify({ ...all, [kind]: [...(all[kind] || []), Math.round(seconds)].slice(-5) }));
  } catch { /* storage is off: the starting values stay */ }
}

/** Bar and time left from the usual duration. It never reaches the end by itself; past the usual time nothing is promised. */
export function guess(seconds, usual) {
  const share = seconds / usual;
  return { percent: share <= 1 ? share * 85 : 85 + 11 * (1 - Math.exp(1 - share)), left: share < 1 ? usual - seconds : null };
}

const READ_STAGE = {
  download: [msg('Getting the files from the portal'), msg('Getting the files from the portal: file {at} of {total}')],
  pages: [msg('Reading pages'), msg('Reading pages: page {at} of {total}')],
  tables: [msg('Reading the tables')],
  scans: [msg('Reading scanned pages'), msg('Reading scanned pages: page {at} of {total}')],
  facts: [msg('Finding dates, amounts and requirements'), msg('Finding dates, amounts and requirements: part {at} of {total}')],
  index: [msg('Getting it ready for your questions')],
  retry: [msg('Our AI is busy. We try again by ourselves in a moment.')],
};
const BID_STAGE = {
  forms: [msg('Finding the tender’s own forms and filling them')],
  sections: [msg('Writing the technical sections'), msg('Writing the technical sections: section {at} of {total}')],
  papers: [msg('Putting the papers together')],
};

/** The words for a stage, with how far it is when there is more than one part. */
function inWords(stages, p) {
  const [plain, counted] = stages[p?.stage] || [];
  if (!plain) return null;
  return counted && p.total > 1 ? tx(counted, { at: Math.min(p.done + 1, p.total), total: p.total }) : tx(plain);
}

/** What a read is doing, in words. */
export function readLabel(progress, ahead = 0) {
  const words = inWords(READ_STAGE, progress);
  if (words) return progress.files > 1 ? `${tx('File {at} of {total}.', { at: Math.min(progress.file, progress.files), total: progress.files })} ${words}` : words;
  if (ahead > 0) return tx(ahead === 1 ? 'Waiting for {n} other file to be read first' : 'Waiting for {n} other files to be read first', { n: ahead });
  return tx('Starting to read');
}

export const bidFileLabel = (progress) => inWords(BID_STAGE, progress) || tx('Making your bid file');

/** Which of "Uploaded, Reading pages, Finding requirements, Ready" is running. */
export function readStep(stage) {
  return { facts: 2, retry: 2, index: 3 }[stage] || 1;
}
