import { Link } from 'react-router-dom';
import { Printer, Check, X, AlertTriangle, CircleHelp } from 'lucide-react';
import { Badge, Button, EmptyState, ErrorState, Notice, SkeletonList } from '../../ui';
import { useCompanyDocuments } from '../../data/hooks';
import { findPaper } from '../../lib/bidpack';
import { closingInfo, formatDate } from '../../lib/format';
import { CitationChip } from './CitationChip';
import { Localized } from './Localized';
import { useTr } from '../../data/localized';

export function DocumentsTab({ t }) {
  const sig = JSON.stringify([t.summary.key_documents_required, t.requirements.length]);
  return <Localized id={t.id} part="documents" sig={sig}><Documents t={t} /></Localized>;
}

function Documents({ t }) {
  const tr = useTr();
  const papers = useCompanyDocuments();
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

  if (papers.isLoading) return <SkeletonList rows={5} h={56} />;
  if (papers.isError) return <ErrorState error={papers.error} onRetry={papers.refetch} />;
  const docs = Array.isArray(papers.data) ? papers.data : papers.data?.documents || [];

  const withStatus = rows.map((r) => {
    const { known, doc } = findPaper(r.name, docs);
    const expired = doc?.expiry_date && closingInfo(doc.expiry_date).tone === 'closed';
    return { ...r, doc, status: !known ? 'yours' : !doc ? 'missing' : expired ? 'expired' : 'ready' };
  });
  const ready = withStatus.filter((r) => r.status === 'ready').length;

  return (
    <div className="stack">
      <div className="row-between">
        <p className="muted">{ready} of {withStatus.length} found in your company papers.</p>
        <Button size="sm" icon={Printer} onClick={() => window.print()}>Print checklist</Button>
      </div>
      {t.unlocked.includes('bid_file') && (
        <Notice action={<Button as={Link} to={`/tenders/${t.id}/bid-file`} size="sm">Open bid file</Button>}>Your bid file has these papers arranged by cover. Fill, sign and upload them there.</Notice>
      )}
      <section className="panel" aria-label="Documents to submit">
        {withStatus.map((r) => (
          <div key={r.name} className="check-row doc-row">
            {r.status === 'ready' ? <Badge tone="pass" icon={Check}>Ready</Badge>
              : r.status === 'expired' ? <Badge tone="warn" icon={AlertTriangle}>Expired</Badge>
              : r.status === 'missing' ? <Badge tone="fail" icon={X}>Missing</Badge>
              : <Badge icon={CircleHelp}>Prepare</Badge>}
            <div className="grow">
              <p className="small strong">{tr(r.name)}</p>
              {r.doc && <p className="xsmall faint">{r.doc.filename}{r.doc.expiry_date ? ` · valid until ${formatDate(r.doc.expiry_date)}` : ''}</p>}
            </div>
            {/* Pages are shown only when verified against the document text. */}
            <CitationChip page={r.page} clause={r.clause} snippet={r.snippet} status={r.citeStatus} />
            {['missing', 'expired'].includes(r.status) && <Button as={Link} to="/company/documents" size="sm" variant="ghost">{r.status === 'expired' ? 'Replace' : 'Upload'}</Button>}
          </div>
        ))}
      </section>
      <p className="xsmall faint">“Found” means your company papers hold a file of that kind. “Prepare” marks forms and papers made for this tender. Check each file before you upload it to the portal.</p>
    </div>
  );
}
