import { Link } from 'react-router-dom';
import { Printer, Check, X, AlertTriangle } from 'lucide-react';
import { Badge, Button, EmptyState } from '../../ui';
import { useVault } from '../../data/hooks';
import { closingInfo, formatDate } from '../../lib/format';
import { CitationChip } from './CitationChip';

const STOP = new Set(['of', 'the', 'and', 'for', 'copy', 'certificate', 'self', 'attested', 'document', 'details', 'a', 'an', 'in', 'to', 'with', 'by']);

function words(s) {
  return (s || '').toLowerCase().replace(/[^a-z0-9 ]/g, ' ').split(/\s+/).filter((w) => w.length > 2 && !STOP.has(w));
}

/** Best-effort match of a required document to an uploaded company document. */
function match(name, docs) {
  const need = words(name);
  if (!need.length) return null;
  let best = null;
  let bestScore = 0;
  for (const d of docs) {
    const have = new Set(words(`${d.doc_type} ${d.category} ${d.filename}`));
    const score = need.filter((w) => have.has(w)).length / need.length;
    if (score > bestScore) { best = d; bestScore = score; }
  }
  return bestScore >= 0.5 ? best : null;
}

export function DocumentsTab({ t }) {
  const vault = useVault();
  const docs = vault.data?.documents || [];
  const listed = (Array.isArray(t.summary.key_documents_required) ? t.summary.key_documents_required : [])
    .map((d) => (typeof d === 'string' ? { name: d } : { name: d.name || d.title || d.document, page: d.page || d.page_number }));
  const fromReqs = t.requirements
    .filter((r) => r.is_mandatory && !r.is_superseded && /doc|legal|registration|certif/i.test(r.category || ''))
    .map((r) => ({ name: r.title, page: r.page_number, snippet: r.exact_snippet, clause: r.clause_ref, citeStatus: r.citation_status }));
  const seen = new Set();
  const rows = [...listed, ...fromReqs].filter((r) => {
    const k = r.name?.toLowerCase().trim();
    if (!k || seen.has(k)) return false;
    seen.add(k);
    return true;
  });

  if (!rows.length) {
    return (
      <EmptyState title="No document list found">
        We couldn’t find a list of documents to submit. Check the NIT section usually titled “documents to be uploaded” or “technical bid”.
      </EmptyState>
    );
  }

  const withStatus = rows.map((r) => {
    const d = match(r.name, docs);
    const expired = d?.expiry_date && closingInfo(d.expiry_date).tone === 'closed';
    return { ...r, doc: d, status: !d ? 'missing' : expired ? 'expired' : 'ready' };
  });
  const ready = withStatus.filter((r) => r.status === 'ready').length;

  return (
    <div className="stack">
      <div className="row-between">
        <p className="muted">{ready} of {withStatus.length} ready in your company papers.</p>
        <Button size="sm" icon={Printer} onClick={() => window.print()}>Print checklist</Button>
      </div>
      <section className="panel" aria-label="Documents to submit">
        {withStatus.map((r) => (
          <div key={r.name} className="check-row">
            {r.status === 'ready' ? <Badge tone="pass" icon={Check}>Ready</Badge>
              : r.status === 'expired' ? <Badge tone="warn" icon={AlertTriangle}>Expired</Badge>
              : <Badge tone="fail" icon={X}>Missing</Badge>}
            <div className="grow">
              <p className="small strong">{r.name}</p>
              {r.doc && <p className="xsmall faint">{r.doc.filename}{r.doc.expiry_date ? ` · valid until ${formatDate(r.doc.expiry_date)}` : ''}</p>}
            </div>
            {/* Pages are shown only when verified against the document text. */}
            <CitationChip page={r.page} clause={r.clause} snippet={r.snippet} status={r.citeStatus} />
            {r.status !== 'ready' && <Button as={Link} to="/company/documents" size="sm" variant="ghost">{r.status === 'expired' ? 'Replace' : 'Upload'}</Button>}
          </div>
        ))}
      </section>
      <p className="xsmall faint">Matching is by document name. Check each file before you upload it to the portal.</p>
    </div>
  );
}
