import { useId, useState } from 'react';
import { AlertTriangle, FileText } from 'lucide-react';
import { citeLabel } from '../../lib/citations';
import { useOpenPage } from './pdfContext';
import { tx } from '../../lib/i18n';

/**
 * "p. 14 · Cl. 3.2" chip that expands the verbatim NIT quote inline. A page is shown only when the quote
 * was found on it (backend services/citations.py); unverified quotes are labelled, never given a page.
 */
export function CitationChip({ page, clause, snippet, status, docId, className }) {
  const [open, setOpen] = useState(false);
  const id = useId();
  const openPage = useOpenPage();
  const c = citeLabel({ page, clause, snippet, status });
  if (!c) return null;
  const quote = String(snippet || '').trim();
  const Icon = c.trusted ? FileText : AlertTriangle;

  return (
    <span className={`cite ${className || ''}`}>
      <button
        type="button"
        className={`page-chip ${c.trusted ? '' : 'cite-unverified'}`}
        aria-expanded={quote ? open : undefined}
        aria-controls={quote ? id : undefined}
        title={c.trusted ? tx('Show the tender text') : tx('Not verified against the document')}
        onClick={() => (quote ? setOpen(!open) : c.page && openPage(c.page, '', docId))}
      >
        <Icon aria-hidden="true" />{c.label}
      </button>
      {open && quote && (
        <span id={id} className="cite-pop" role="region" aria-label={tx('Tender text')}>
          {c.warning && <span className="cite-warn">{c.warning}</span>}
          <q className="cite-quote">{quote}</q>
          {c.page && (
            <button type="button" className="link-btn small" onClick={() => openPage(c.page, quote.slice(0, 120), docId)}>
              {tx('Open page {page}', { page: c.page })}
            </button>
          )}
        </span>
      )}
    </span>
  );
}
