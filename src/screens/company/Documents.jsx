import { useCallback, useRef, useState } from 'react';
import { FileText, RefreshCw, Trash2, Upload } from 'lucide-react';
import { Badge, Button, Dialog, EmptyState, ErrorState, Notice, SkeletonList, useToast, Thinking, Working } from '../../ui';
import { useCompanyDocuments, useCredits } from '../../data/hooks';
import { Certificates } from './Certificates';
import { useChangeDocKind, useDeleteCompanyDoc, useUploadCompanyDoc } from '../../data/company';
import { usePendingFacts } from '../../data/verdict';
import { useCan } from '../../data/platform';
import { closingInfo, formatDate } from '../../lib/format';
import { msg, tx, txCount } from '../../lib/i18n';
import { paperKind } from './PapersDrop';

const MAX_MB = 25;
const ACCEPT = '.pdf,.docx,.png,.jpg,.jpeg,.webp';
const KINDS = ['gst_cert', 'pan_card', 'incorporation_cert', 'msme_udyam', 'audited_balance_sheet', 'ca_turnover_cert', 'net_worth_cert', 'solvency_cert', 'work_order',
  'completion_cert', 'similar_work_summary', 'iso_cert', 'contractor_license', 'epf_esic', 'custom'];

const CATEGORY_LABEL = {
  registration_identity: msg('Registration and tax'),
  financial: msg('Financial'),
  work_experience: msg('Experience'),
  certifications_licenses: msg('Licences and certificates'),
};

const FACT_LABEL = {
  company_name: msg('company name'),
  gstin: 'GSTIN',
  pan: 'PAN',
  msme_reg_no: msg('Udyam number'),
  signatory_name: msg('signatory'),
  turnover_years: msg('turnover'),
  max_turnover_a_inr: msg('turnover'),
  net_worth_inr: msg('net worth'),
  solvency_inr: msg('solvency amount'),
  projects: msg('completed works'),
  project_value_inr: msg('completed work'),
  certificate_name: msg('certificate name'),
  issuer: msg('issuer'),
  valid_until: msg('expiry date'),
};

const ACRONYM = /\b(pan|gst|gstin|msme|epf|esic|iso|itr|ca|dsc|poa|bis|jv|cpwd|pwd|udin|esi|pf|bocw|nsic|dpiit)\b/gi;
const sentence = (s) => {
  const t = String(s || '').replace(/_/g, ' ').trim();
  return t ? (t.charAt(0).toUpperCase() + t.slice(1).toLowerCase()).replace(ACRONYM, (w) => w.toUpperCase()) : t;
};

function expiryState(doc, now = Date.now()) {
  if (!doc.expiry_date) return 'ok';
  const { tone, days } = closingInfo(doc.expiry_date, now);
  if (tone === 'closed') return 'expired'; // the last valid day still counts
  if (days !== null && days <= 30) return 'expiring';
  return 'ok';
}

function RowStatus({ docs, mandatory }) {
  if (!docs.length) return <Badge tone={mandatory ? 'warn' : undefined}>{tx('Missing')}</Badge>;
  const states = docs.map((d) => expiryState(d));
  if (states.includes('expired')) return <Badge tone="fail">{tx('Expired')}</Badge>;
  if (states.includes('expiring')) return <Badge tone="time">{tx('Expiring within 30 days')}</Badge>;
  return <Badge tone="pass">{tx('Uploaded')}</Badge>;
}

/** What we honestly know about a stored file. */
function ReadResult({ doc }) {
  const pending = usePendingFacts();
  const waiting = Array.isArray(pending.data) && pending.data.some((f) => f.document_id === doc.id);
  const facts = doc.extracted_facts || {};
  const found = [...new Set(
    Object.entries(facts)
      .filter(([, v]) => v !== null && v !== '' && !(Array.isArray(v) && !v.length))
      .map(([k]) => FACT_LABEL[k])
      .filter(Boolean),
  )];
  if (['pending', 'processing', 'queued'].includes(doc.analysis_status)) {
    return <span className="xsmall faint"><Thinking label={tx('Reading the file…')} /></span>;
  }
  if (doc.analysis_status === 'tender') {
    return <span className="xsmall text-warn">{tx('This looks like a tender notice. Use “Add tender” to read it.')}</span>;
  }
  if (['failed', 'error'].includes(doc.analysis_status)) {
    return <span className="xsmall faint">{tx('Stored. We couldn’t read the text, so nothing was filled in.')}</span>;
  }
  if (!found.length) return <span className="xsmall faint">{tx('Stored. We didn’t find details to use.')}</span>;
  return <span className="xsmall muted">{tx('We read: {list}.', { list: found.map((f) => tx(f)).join(', ') })}{waiting && ` ${tx('Nothing is used until you confirm it.')}`}</span>;
}

function DocFile({ doc, busy, onReplace, onDelete }) {
  const exp = expiryState(doc);
  const kind = useChangeDocKind();
  const can = useCan();
  const reading = doc.analysis_status === 'processing';
  return (
    <li className="co-file">
      <FileText aria-hidden="true" className="co-file-icon" />
      <div className="grow stack-sm co-file-main">
        <span className="small strong co-file-name">{doc.filename}</span>
        <span className="xsmall faint">
          {tx('Uploaded {date}', { date: formatDate(doc.created_at) })}
          {doc.expiry_date && (
            <>
              {' · '}
              <span className={exp === 'expired' ? 'co-expired' : exp === 'expiring' ? 'co-expiring' : undefined}>
                {tx(exp === 'expired' ? 'Expired {date}' : 'Valid till {date}', { date: formatDate(doc.expiry_date) })}
              </span>
            </>
          )}
        </span>
        <ReadResult doc={doc} />
        {!reading && (
          <label className="row xsmall muted co-kind">
            {tx('Kind of paper')}
            <select className="select" value={KINDS.includes(doc.doc_type) ? doc.doc_type : 'custom'} disabled={!can.edit || busy || kind.isPending}
              onChange={(e) => kind.mutate({ id: doc.id, docType: e.target.value })}>
              {KINDS.map((k) => <option key={k} value={k}>{paperKind(k)}</option>)}
            </select>
          </label>
        )}
        {kind.isError && <span className="field-error" role="alert">{kind.error.message}</span>}
      </div>
      <div className="row co-file-actions">
        {can.edit && <Button size="sm" icon={RefreshCw} onClick={onReplace} disabled={busy}>{tx('Replace')}</Button>}
        {can.manage && <Button size="sm" variant="ghost" icon={Trash2} onClick={onDelete} disabled={busy}>{tx('Delete')}</Button>}
      </div>
    </li>
  );
}

/** "X / 30 free document reads used today" from the server's IST-day counter (same key as its 429 cap). */
function DailyReads({ used, limit }) {
  if (typeof used !== 'number' || !limit) return null;
  const left = Math.max(0, limit - used);
  const count = { used: <span className="num strong">{used} / {limit}</span> };
  if (left === 0) return <Notice tone="warn">{tx('{used} free document reads used today. You can add more tomorrow.', count)}</Notice>;
  return <p className={`small ${left <= 5 ? 'text-warn' : 'muted'}`} role="status">{tx('{used} free document reads used today', count)}{left <= 5 && ` · ${tx('{n} left', { n: left })}`}</p>;
}

export default function Documents({ vault }) {
  const docsQ = useCompanyDocuments();
  const upload = useUploadCompanyDoc();
  const credits = useCredits();
  const can = useCan();
  const { toast } = useToast();
  const input = useRef(null);
  const target = useRef(null);
  const [error, setError] = useState(null);
  const [deleting, setDeleting] = useState(null);
  const closeDelete = useCallback(() => setDeleting(null), []);

  const checklist = Array.isArray(vault.recommended_checklist) ? vault.recommended_checklist : [];
  const docs = Array.isArray(docsQ.data) ? docsQ.data : [];
  const known = new Set(checklist.flatMap((c) => (c.docs || []).map((d) => d.doc_type)));
  const others = docs.filter((d) => !known.has(d.doc_type));

  const pick = (t) => {
    target.current = t;
    setError(null);
    input.current?.click();
  };

  const onFile = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    const t = target.current;
    if (!file || !t) return;
    if (file.size > MAX_MB * 1024 * 1024) {
      setError(tx('“{name}” is larger than {max} MB. Compress the scan or split it, then upload again.', { name: file.name, max: MAX_MB }));
      return;
    }
    try {
      const doc = await upload.mutateAsync({ file, category: t.category, docType: t.docType, replaceId: t.replaceId });
      const n = doc?.to_confirm || 0;
      if (doc?.analysis_status === 'processing') toast(tx('Uploaded. We are reading the scan, it takes about a minute.'));
      else toast(n ? tx('Uploaded. {count} to confirm', { count: txCount(n, 'detail') }) : t.replaceId ? tx('Replaced') : tx('Uploaded'));
    } catch (err) {
      setError(tx('“{name}” wasn’t uploaded: {reason} Try again.', { name: file.name, reason: err?.message || tx('the server didn’t respond.') }));
    }
  };

  const busyFor = (docType) => upload.isPending && upload.variables?.docType === docType;

  if (docsQ.isLoading) return <SkeletonList rows={5} h={56} />;
  if (docsQ.isError) return <ErrorState title={tx('Your documents didn’t load.')} error={docsQ.error} onRetry={docsQ.refetch} />;

  return (
    <div className="stack">
      <input ref={input} type="file" accept={ACCEPT} className="visually-hidden" tabIndex={-1} aria-hidden="true" onChange={onFile} />
      <p className="small muted">
        {tx('PDF, Word, JPG or PNG up to {max} MB. We read each file and ask you to confirm what we find, like turnover or expiry dates. You can upload more than one file of each type.', { max: MAX_MB })}
      </p>
      <DailyReads used={credits.data?.docReadsUsed} limit={credits.data?.docReadsLimit} />
      {error && <Notice tone="fail">{error}</Notice>}
      {upload.isPending && (
        <div className="panel panel-pad">
          <Working kind="company_doc" label={tx('Uploading and reading “{name}”', { name: upload.variables?.file?.name })} />
        </div>
      )}

      {checklist.length === 0 && docs.length === 0 && (
        <EmptyState
          icon={FileText}
          title={tx('No documents yet')}
          actions={can.edit && <Button variant="primary" icon={Upload} onClick={() => pick({ category: 'other', docType: 'custom' })}>{tx('Upload a document')}</Button>}
        >
          {tx('Upload your GST certificate, PAN, turnover certificate and completion certificates.')}
        </EmptyState>
      )}

      {checklist.map((cat) => {
        const items = cat.docs || [];
        const have = items.filter((d) => docs.some((x) => x.doc_type === d.doc_type)).length;
        return (
          <section key={cat.category} className="panel" aria-labelledby={`cat-${cat.category}`}>
            <div className="panel-head">
              <h2 id={`cat-${cat.category}`}>{tx(CATEGORY_LABEL[cat.category] || cat.category_label)}</h2>
              <span className="small faint num">{tx('{have} of {total} uploaded', { have, total: items.length })}</span>
            </div>
            <ul className="ledger co-doclist">
              {items.map((item) => {
                const files = docs.filter((x) => x.doc_type === item.doc_type);
                const busy = busyFor(item.doc_type);
                const mandatory = item.priority === 'Mandatory';
                return (
                  <li key={item.doc_type} className="co-docrow">
                    <div className="co-docrow-head">
                      <div className="grow stack-sm">
                        <span className="strong">{tx(sentence(item.title))}</span>
                        {item.subtitle && <span className="xsmall faint">{tx(item.subtitle)}</span>}
                      </div>
                      <div className="row co-docrow-side">
                        {mandatory && !files.length && <span className="xsmall faint">{tx('Usually required')}</span>}
                        <RowStatus docs={files} mandatory={mandatory} />
                        {can.edit && <Button
                          size="sm"
                          icon={Upload}
                          loading={busy && !upload.variables?.replaceId}
                          disabled={upload.isPending}
                          onClick={() => pick({ category: cat.category, docType: item.doc_type })}
                        >
                          {files.length ? tx('Add another') : tx('Upload')}
                        </Button>}
                      </div>
                    </div>
                    {files.length > 0 && (
                      <ul className="co-files">
                        {files.map((f) => (
                          <DocFile
                            key={f.id}
                            doc={f}
                            busy={upload.isPending}
                            onReplace={() => pick({ category: cat.category, docType: item.doc_type, replaceId: f.id })}
                            onDelete={() => setDeleting(f)}
                          />
                        ))}
                      </ul>
                    )}
                  </li>
                );
              })}
            </ul>
          </section>
        );
      })}

      {(others.length > 0 || checklist.length > 0) && (
        <section className="panel" aria-labelledby="cat-other">
          <div className="panel-head">
            <h2 id="cat-other">{tx('Other documents')}</h2>
            {can.edit && <Button size="sm" icon={Upload} disabled={upload.isPending} onClick={() => pick({ category: 'other', docType: 'custom' })}>
              {tx('Upload other')}
            </Button>}
          </div>
          {others.length === 0 ? (
            <p className="panel-body small faint">{tx('Anything else tenders ask for, like a power of attorney or an affidavit.')}</p>
          ) : (
            <ul className="co-files co-files-flush">
              {others.map((f) => (
                <DocFile
                  key={f.id}
                  doc={f}
                  busy={upload.isPending}
                  onReplace={() => pick({ category: f.category || 'other', docType: f.doc_type || 'custom', replaceId: f.id })}
                  onDelete={() => setDeleting(f)}
                />
              ))}
            </ul>
          )}
        </section>
      )}

      <Certificates list={vault.certificates || []} />

      {deleting && <DeleteDocDialog doc={deleting} onClose={closeDelete} />}
    </div>
  );
}

function DeleteDocDialog({ doc, onClose }) {
  const del = useDeleteCompanyDoc();
  const { toast } = useToast();
  const onDelete = async () => {
    try {
      await del.mutateAsync(doc.id);
      toast(tx('Deleted'));
      onClose();
    } catch {
      // Shown below.
    }
  };
  return (
    <Dialog
      open
      onClose={onClose}
      title={tx('Delete this document?')}
      description={doc.filename}
      footer={(
        <>
          <Button variant="ghost" onClick={onClose}>{tx('Keep it')}</Button>
          <Button variant="danger" onClick={onDelete} loading={del.isPending}>{tx('Delete document')}</Button>
        </>
      )}
    >
      {del.isError ? (
        <Notice tone="fail">{tx('The document wasn’t deleted: {reason} Try again.', { reason: del.error?.message || tx('the server didn’t respond.') })}</Notice>
      ) : (
        <p className="small muted">
          {tx('The file is removed from BidBharo, along with details from it you have not confirmed. Details you confirmed stay.')}
        </p>
      )}
    </Dialog>
  );
}
