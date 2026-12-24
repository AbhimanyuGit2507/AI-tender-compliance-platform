// How long things take: wording, and a per-browser memory of usual durations for work the server cannot measure.

/** 8 → "8 s", 75 → "1 min 15 s". `rough` rounds as an estimate should be: "2 min", "40 s". */
export function formatSpan(seconds, rough = false) {
  let s = Math.max(0, Math.floor(Number(seconds) || 0));
  if (rough) {
    if (s >= 90) return `${Math.round(s / 60)} min`;
    s = s > 20 ? Math.ceil(s / 5) * 5 : Math.max(s, 1);
    return s >= 60 ? '1 min' : `${s} s`;
  }
  if (s < 60) return `${s} s`;
  if (s < 3600) return s % 60 ? `${Math.floor(s / 60)} min ${s % 60} s` : `${s / 60} min`;
  return `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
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
  download: (p) => `Getting the files from the portal${count(p, 'file')}`,
  pages: (p) => `Reading pages${count(p, 'page')}`,
  tables: () => 'Reading the tables',
  scans: (p) => `Reading scanned pages${count(p, 'page')}`,
  facts: (p) => `Finding dates, amounts and requirements${count(p, 'part')}`,
  index: () => 'Getting it ready for your questions',
  retry: () => 'Our AI is busy. We try again by ourselves in a moment.',
};
const BID_STAGE = {
  forms: () => 'Finding the tender’s own forms and filling them',
  sections: (p) => `Writing the technical sections${count(p, 'section')}`,
  papers: () => 'Putting the papers together',
};

function count(p, unit) {
  return p.total > 1 ? `: ${unit} ${Math.min(p.done + 1, p.total)} of ${p.total}` : '';
}

/** What a read is doing, in words. */
export function readLabel(progress, ahead = 0) {
  const words = progress && READ_STAGE[progress.stage]?.(progress);
  if (words) return progress.files > 1 ? `File ${Math.min(progress.file, progress.files)} of ${progress.files}. ${words}` : words;
  if (ahead > 0) return `Waiting for ${ahead} ${ahead === 1 ? 'other file' : 'other files'} to be read first`;
  return 'Starting to read';
}

export const bidFileLabel = (progress) => (progress && BID_STAGE[progress.stage]?.(progress)) || 'Making your bid file';

/** Which of "Uploaded, Reading pages, Finding requirements, Ready" is running. */
export function readStep(stage) {
  return { facts: 2, retry: 2, index: 3 }[stage] || 1;
}
