import { Link } from 'react-router-dom';
import { Printer, Check, X, AlertTriangle, CircleHelp } from 'lucide-react';
import { Badge, Button, EmptyState, ErrorState, Notice, SkeletonList } from '../../ui';
import { useCompanyDocuments } from '../../data/hooks';
import { findPaper } from '../../lib/bidpack';
import { checklist } from '../../lib/checklist';
import { closingInfo, formatDate } from '../../lib/format';
import { CitationChip } from './CitationChip';
import { Localized } from './Localized';
import { useTr } from '../../data/localized';
import { tx } from '../../lib/i18n';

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
    .map((r) => ({ name: r.title, page: r.page_number, snippet: r.exact_snippet, clause: r.clause_ref, citeStatus: r.citation_status, docId: r.source_doc_id }));
  const { papers: rows, others } = checklist(listed, fromReqs);

  if (!rows.length && !others.length) {
    return (
      <EmptyState title={tx('No document list found')}>
        {tx('We couldn’t find a list of documents to submit. Check the NIT section usually titled “documents to be uploaded” or “technical bid”.')}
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
        <p className="muted">{tx('{ready} of {withStatus} found in your company papers.', { ready, withStatus: withStatus.length })}</p>
        <Button size="sm" icon={Printer} onClick={() => window.print()}>{tx('Print checklist')}</Button>
      </div>
      {t.unlocked.includes('bid_file') && (
        <Notice action={<Button as={Link} to={`/tenders/${t.id}/bid-file`} size="sm">{tx('Open bid file')}</Button>}>{tx('Your bid file has these papers arranged by cover. Fill, sign and upload them there.')}</Notice>
      )}
      <section className="panel" aria-label={tx('Papers to put in the bid')}>
        {withStatus.map((r) => (
          <div key={r.name} className="check-row doc-row">
            {r.status === 'ready' ? <Badge tone="pass" icon={Check}>{tx('Ready')}</Badge>
              : r.status === 'expired' ? <Badge tone="warn" icon={AlertTriangle}>{tx('Expired')}</Badge>
              : r.status === 'missing' ? <Badge tone="fail" icon={X}>{tx('Missing')}</Badge>
              : <Badge icon={CircleHelp}>{tx('Prepare')}</Badge>}
            <div className="grow">
              <p className="small strong">{tr(r.name)}</p>
              {r.doc && <p className="xsmall faint">{r.doc.filename}{r.doc.expiry_date ? tx(' · valid until {expiry_date}', { expiry_date: formatDate(r.doc.expiry_date) }) : ''}</p>}
            </div>
            {/* Pages are shown only when verified against the document text. */}
            <CitationChip page={r.page} clause={r.clause} snippet={r.snippet} status={r.citeStatus} docId={r.docId} />
            {['missing', 'expired'].includes(r.status) && <Button as={Link} to="/company/documents" size="sm" variant="ghost">{r.status === 'expired' ? tx('Replace') : tx('Upload')}</Button>}
          </div>
        ))}
      </section>
      {others.length > 0 && (
        <details className="panel doc-others">
          <summary>{tx('Other conditions in the same clauses ({n})', { n: others.length })}</summary>
          <p className="small muted">{tx('These name no paper to upload. Read them before you bid.')}</p>
          {others.map((r) => (
            <div key={r.name} className="check-row doc-row">
              <p className="grow small">{tr(r.name)}</p>
              <CitationChip page={r.page} clause={r.clause} snippet={r.snippet} status={r.citeStatus} docId={r.docId} />
            </div>
          ))}
        </details>
      )}
      <p className="xsmall faint">{tx('“Found” means your company papers hold a file of that kind. “Prepare” marks forms and papers made for this tender. Check each file before you upload it to the portal.')}</p>
    </div>
  );
}
