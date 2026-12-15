// Citation chip text. Statuses come from backend/app/services/citations.py:
// verified | relocated (page corrected to where the quote really is) | unverified (quote not found) | null (legacy).

const clauseText = (c) => {
  const s = String(c || '').trim();
  if (!s) return null;
  return /^(cl|clause|section|sec|para|annex)/i.test(s) ? s : `Cl. ${s}`;
};

/**
 * @param {{ page?: number|null, clause?: string|null, snippet?: string|null, status?: string|null }} c
 * @returns {{ label: string, page: number|null, trusted: boolean, warning: string|null } | null}
 */
export function citeLabel({ page = null, clause = null, snippet = null, status = null } = {}) {
  const cl = clauseText(clause);
  if (status === 'unverified') {
    if (!cl && !snippet) return null;
    return {
      label: [cl, 'not found word-for-word'].filter(Boolean).join(' · '),
      page: null,
      trusted: false,
      warning: 'We couldn’t find this exact text in the tender document. Read the clause yourself before relying on it.',
    };
  }
  if (status === 'verified' || status === 'relocated') {
    if (!page) return null;
    return { label: [`p. ${page}`, cl].filter(Boolean).join(' · '), page, trusted: true, warning: null };
  }
  // Legacy row, never checked: never show a page we didn't verify.
  if (!cl && !snippet) return null;
  return { label: [cl, 'page not checked'].filter(Boolean).join(' · '), page: null, trusted: false, warning: null };
}
