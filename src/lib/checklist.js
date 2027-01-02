import { findPaper } from './bidpack';

// The tender's own list of papers, plus the papers its clauses ask for. The same paper is often named in five places
// ("GST registration mandatory", "GST registration", the annexure's checklist): it is one row here, with the clause's page.
const SAYS_NOTHING = new Set(('a an the of for to and or with as per in on by be is any all must shall should mandatory required requirement requirements '
  + 'submission submit submitted submitting upload uploaded valid copy copies signed signing signature duly filled need needed').split(' '));
const PAPER = /affidavit|undertaking|declaration|certificat|\bforms?\b|annexure|appendix|proforma|schedule|power of attorney|\bbonds?\b|bank guarantee|guarantee form|licen[cs]e|registration|\bpact\b|integrity agreement|enlistment|demand draft|receipt|\breports?\b|statement|balance sheet|\bdeed\b|stamp paper|letter|catalogue|data ?sheet|brochure|credentials?|(?:technical|financial|price) bid|\bboq\b|\bdsc\b|\bemd\b/i;
// "Disqualification for breach of Integrity Pact" names a paper but asks for none.
const WARNS = /forfeit|prohibit|disqualif|penalt|breach|violat|transgress|liabilit|debar|blacklist|offence|restrict|withdraw|abandon|confidential/i;
const WRITTEN = /affidavit|undertaking|declaration|certificat/i;

const key = (w) => (w.length > 3 ? w.replace(/s$/, '') : w).slice(0, 7);
const words = (name) => new Set(String(name).toLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu, ' ').trim().split(' ')
  .filter((w) => w && !SAYS_NOTHING.has(w)).map(key));
const within = (a, b) => a.size > 0 && [...a].every((w) => b.has(w));

function asksForAPaper(r) {
  if (!/[a-z]{3}/i.test(r.name)) return true; // a title in another script is not judged by English words
  if (WARNS.test(r.name)) return WRITTEN.test(r.name);
  return PAPER.test(r.name) || findPaper(r.name, []).known;
}

/** {papers, others}: what to put in the bid, and the remaining clauses of the same kind, so that nothing goes unseen. */
export function checklist(listed, requirements) {
  const papers = [];
  const others = [];
  const add = (row, own) => {
    const name = String(row.name || '').trim();
    const w = words(name);
    if (!name) return;
    const same = papers.filter((p) => p.name.toLowerCase() === name.toLowerCase() || (!own && within(w, p.words)));
    if (!same.length) {
      papers.push({ ...row, name, words: w });
    } else if (same.length === 1 && !same[0].page && !same[0].snippet && (row.page || row.snippet)) { // two affidavits: no telling whose page it is
      const { page, clause, snippet, citeStatus, docId } = row;
      Object.assign(same[0], { page, clause, snippet, citeStatus, docId });
    }
  };
  listed.forEach((r) => add(r, true));
  for (const r of requirements) {
    if (!r.name) continue;
    if (asksForAPaper(r)) add(r, false);
    else if (!others.some((o) => o.name.toLowerCase() === r.name.toLowerCase())) others.push(r);
  }
  return { papers: papers.map(({ words: _, ...p }) => p), others };
}
