// Small rules of the bid file, BOQ and Documents screens. No server calls.

const WHO = { 'your CA': 'Needs your CA', 'a notary': 'Needs a notary', 'your bank': 'Needs your bank', 'your client': 'Needs your client' };

/** Badge for one paper: {tone, label}. "Sign and stamp" is said, because we never sign anything. */
export function itemStatus(it) {
  if (it.state === 'after_award') return { tone: null, label: 'Only if you win' };
  if (it.state === 'left_out') return { tone: null, label: 'Not needed' };
  if (it.state === 'check_need') return { tone: 'warn', label: 'Check if needed' };
  if (it.state === 'needs_other') return { tone: 'navy', label: WHO[it.who] || 'Needs someone else' };
  if (it.state === 'needs_you') return { tone: 'warn', label: it.blank_count ? `${it.blank_count} to fill` : 'Needs you' };
  if (it.files?.length || it.signed_off) return { tone: 'pass', label: 'Done' };
  return { tone: 'pass', label: it.has_document ? 'Ready to sign' : 'Ready' };
}

/** States that do not count in the bid file. */
export const NOT_IN_FILE = ['after_award', 'left_out', 'check_need'];

/** "Cover 2, Financial": where the paper with this id sits in the bid file. */
export function coverOf(pack, itemId) {
  const no = pack?.items?.find((x) => x.id === itemId)?.cover;
  const cover = pack?.covers?.find((c) => c.no === no);
  return cover ? `Cover ${cover.no}, ${cover.name}` : null;
}

/** The one line that says where the bid stands: {tone, label}. "Ready to submit" only when nothing is open. */
export function packStatus(pack) {
  const blockers = pack.checks.filter((c) => c.severity === 'blocker').length;
  if (blockers) return { tone: 'fail', label: `${blockers} to fix` };
  const held = pack.checks.filter((c) => c.holds);
  if (pack.ready && pack.reviewed !== false && !held.length) return { tone: 'pass', label: 'Ready to submit' };
  return held.some((c) => !['lines', 'unread_pages'].includes(c.id)) ? { tone: 'warn', label: `${held.length} to check` } : { tone: 'warn', label: 'Read the lines below' };
}

/** Lines in reading order as [key, "Page 4", lines]; the file is named when they come from more than one. */
export function byPage(lines) {
  const many = new Set(lines.map((x) => x.source?.filename)).size > 1;
  const out = new Map();
  for (const x of lines) {
    const key = `${x.source?.filename}-${x.source?.page}`;
    if (!out.has(key)) out.set(key, [key, `${many && x.source?.filename ? `${x.source.filename}, page` : 'Page'} ${x.source?.page}`, []]);
    out.get(key)[2].push(x);
  }
  return [...out.values()];
}

const NEEDS = { stamp_paper: 'stamp paper', notary: 'a notary', ca: 'your CA' };
export const needsText = (needs = []) => {
  const names = needs.map((n) => NEEDS[n]).filter(Boolean);
  return names.length ? `This paper needs ${names.join(' and ')}.` : '';
};

/** Typed or pasted rates: "1,250.50", "₹ 80", "Rs. 80/-". Returns a plain number string, '' to clear, or null when it is not a rate. */
export function cleanRate(text) {
  const s = String(text ?? '').replace(/₹|rs\.?|inr|\/-|[\s,]/gi, '');
  if (s === '') return '';
  return /^\d{1,11}(\.\d*)?$|^\.\d+$/.test(s) ? s : null;
}

/** A column copied from Excel, for the rows from `start` down. Rows past the end and cells that are not rates are skipped. */
export function pasteRates(text, ids, start) {
  const cells = String(text).replace(/\r/g, '').replace(/\n$/, '').split('\n').map((line) => line.split('\t')[0]);
  const out = {};
  cells.forEach((cell, n) => {
    const rate = cleanRate(cell);
    if (ids[start + n] && rate) out[ids[start + n]] = rate;
  });
  return out;
}

/** The department's rate changed by a percentage, rounded to the paisa without floating point drift. */
export function rateAtPercent(rate, percent) {
  const [r, p] = [Math.round(Number(rate) * 100), Math.round(Number(percent) * 100)];
  if (!Number.isFinite(r) || !Number.isFinite(p) || r <= 0 || p <= -10000) return null;
  return (Math.round((r * (10000 + p)) / 10000) / 100).toFixed(2);
}

// What a named paper is, by the words tenders use. A paper of a known kind is matched only to files of that kind:
// "EPF registration" must never be ticked by a GST registration certificate.
const PAPER_KINDS = [
  [/\bpan\b|permanent account/i, ['pan_card']],
  [/\bgst(in)?\b/i, ['gst_cert']],
  [/udyam|msme|\bmses?\b|\bnsic\b/i, ['msme_udyam']],
  [/turnover/i, ['ca_turnover_cert']],
  [/balance sheet|income tax return|\bitrs?\b|audited/i, ['audited_balance_sheet']],
  [/incorporation|partnership deed|memorandum of association|firm registration/i, ['incorporation_cert']],
  [/solvency/i, ['solvency_cert']],
  [/net ?-?worth/i, ['net_worth_cert']],
  [/completion|performance certificate|experience certificate/i, ['completion_cert']],
  [/work orders?\b|letter of award/i, ['work_order']],
  [/\bepf\b|\besic?\b|provident fund/i, ['epf_esic']],
  [/\biso\b/i, ['iso_cert']],
  [/contractor.*(licen[cs]e|registration|class)|(licen[cs]e|registration|enlistment).*contractor|electrical licen/i, ['contractor_license']],
];

/** {known, doc}: whether we know this kind of paper, and the newest company file of that kind. */
export function findPaper(name, docs) {
  const kind = PAPER_KINDS.find(([re]) => re.test(name || ''));
  if (!kind) return { known: false, doc: null };
  const doc = docs.filter((d) => kind[1].includes(d.doc_type)).sort((a, b) => String(b.created_at || '').localeCompare(String(a.created_at || '')))[0] || null;
  return { known: true, doc };
}
