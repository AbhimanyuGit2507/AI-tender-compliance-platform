import { useCallback, useRef, useState } from 'react';
import { FileText, RefreshCw, Trash2, Upload } from 'lucide-react';
import { Badge, Button, Dialog, EmptyState, ErrorState, Notice, SkeletonList, useToast, Thinking, Working } from '../../ui';
import { useCompanyDocuments, useCredits } from '../../data/hooks';
import { Certificates } from './Certificates';
import { useDeleteCompanyDoc, useUploadCompanyDoc } from '../../data/company';
import { formatDate, pluralize } from '../../lib/format';

const MAX_MB = 25;
const ACCEPT = '.pdf,.png,.jpg,.jpeg,.webp';

const CATEGORY_LABEL = {
  registration_identity: 'Registration and tax',
  financial: 'Financial',
  work_experience: 'Experience',
  certifications_licenses: 'Licences and certificates',
};

const FACT_LABEL = {
  company_name: 'company name',
  gstin: 'GSTIN',
  pan: 'PAN',
  msme_reg_no: 'Udyam number',
  signatory_name: 'signatory',
  turnover_years: 'turnover',
  max_turnover_a_inr: 'turnover',
  net_worth_inr: 'net worth',
  solvency_inr: 'solvency amount',
  projects: 'completed works',
  project_value_inr: 'completed work',
  certificate_name: 'certificate name',
  issuer: 'issuer',
  valid_until: 'expiry date',
};

const ACRONYM = /\b(pan|gst|gstin|msme|epf|esic|iso|itr|ca|dsc|poa|bis|jv|cpwd|pwd|udin|esi|pf|bocw|nsic|dpiit)\b/gi;
const sentence = (s) => {
  const t = String(s || '').replace(/_/g, ' ').trim();
  return t ? (t.charAt(0).toUpperCase() + t.slice(1).toLowerCase()).replace(ACRONYM, (w) => w.toUpperCase()) : t;
};

function expiryState(doc, now = Date.now()) {
  if (!doc.expiry_date) return 'ok';
  const days = (new Date(doc.expiry_date).getTime() - now) / 86400000;
  if (Number.isNaN(days)) return 'ok';
  if (days < 0) return 'expired';
  if (days <= 30) return 'expiring';
  return 'ok';
}

function RowStatus({ docs, mandatory }) {
  if (!docs.length) return <Badge tone={mandatory ? 'warn' : undefined}>Missing</Badge>;
  const states = docs.map((d) => expiryState(d));
  if (states.includes('expired')) return <Badge tone="fail">Expired</Badge>;
  if (states.includes('expiring')) return <Badge tone="time">Expiring within 30 days</Badge>;
  return <Badge tone="pass">Uploaded</Badge>;
}

/** What we honestly know about a stored file. */
function ReadResult({ doc }) {
  const facts = doc.extracted_facts || {};
  const found = [...new Set(
    Object.entries(facts)
      .filter(([, v]) => v !== null && v !== '' && !(Array.isArray(v) && !v.length))
      .map(([k]) => FACT_LABEL[k])
      .filter(Boolean),
  )];
  if (['pending', 'processing', 'queued'].includes(doc.analysis_status)) {
    return <span className="xsmall faint"><Thinking label="Reading the file…" /></span>;
  }
  if (['failed', 'error'].includes(doc.analysis_status)) {
    return <span className="xsmall faint">Stored. We couldn’t read the text, so nothing was filled in.</span>;
  }
  if (!found.length) return <span className="xsmall faint">Stored. We didn’t find details to use.</span>;
  return <span className="xsmall muted">We read: {found.join(', ')}. Nothing is used until you confirm it.</span>;
}

function DocFile({ doc, busy, onReplace, onDelete }) {
  const exp = expiryState(doc);
  return (
    <li className="co-file">
      <FileText aria-hidden="true" className="co-file-icon" />
      <div className="grow stack-sm co-file-main">
        <span className="small strong co-file-name">{doc.filename}</span>
        <span className="xsmall faint">
          Uploaded {formatDate(doc.created_at)}
          {doc.expiry_date && (
            <>
              {' · '}
              <span className={exp === 'expired' ? 'co-expired' : exp === 'expiring' ? 'co-expiring' : undefined}>
                {exp === 'expired' ? 'Expired' : 'Valid till'} {formatDate(doc.expiry_date)}
              </span>
            </>
          )}
        </span>
        <ReadResult doc={doc} />
      </div>
      <div className="row co-file-actions">
        <Button size="sm" icon={RefreshCw} onClick={onReplace} disabled={busy}>Replace</Button>
        <Button size="sm" variant="ghost" icon={Trash2} onClick={onDelete} disabled={busy}>Delete</Button>
      </div>
    </li>
  );
}

/** "X / 30 free document reads used today" from the server's IST-day counter (same key as its 429 cap). */
function DailyReads({ used, limit }) {
  if (typeof used !== 'number' || !limit) return null;
  const left = Math.max(0, limit - used);
  const text = <><span className="num strong">{used} / {limit}</span> free document reads used today</>;
  if (left === 0) return <Notice tone="warn">{text}. You can add more tomorrow.</Notice>;
  return <p className={`small ${left <= 5 ? 'text-warn' : 'muted'}`} role="status">{text}{left <= 5 && ` · ${left} left`}</p>;
}

export default function Documents({ vault }) {
  const docsQ = useCompanyDocuments();
  const upload = useUploadCompanyDoc();
  const credits = useCredits();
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
      setError(`“${file.name}” is larger than ${MAX_MB} MB. Compress the scan or split it, then upload again.`);
      return;
    }
    try {
      const doc = await upload.mutateAsync({ file, category: t.category, docType: t.docType, replaceId: t.replaceId });
      const n = doc?.to_confirm || 0;
      toast(n ? `Uploaded. ${pluralize(n, 'detail')} to confirm` : t.replaceId ? 'Replaced' : 'Uploaded');
    } catch (err) {
      setError(`“${file.name}” wasn’t uploaded: ${err?.message || 'the server didn’t respond.'} Try again.`);
    }
  };

  const busyFor = (docType) => upload.isPending && upload.variables?.docType === docType;

  if (docsQ.isLoading) return <SkeletonList rows={5} h={56} />;
  if (docsQ.isError) return <ErrorState title="Your documents didn’t load." error={docsQ.error} onRetry={docsQ.refetch} />;

  return (
    <div className="stack">
      <input ref={input} type="file" accept={ACCEPT} className="visually-hidden" tabIndex={-1} aria-hidden="true" onChange={onFile} />
      <p className="small muted">
        PDF, JPG or PNG up to {MAX_MB} MB. We read each file and ask you to confirm what we find, like turnover or expiry dates.
        You can upload more than one file of each type.
      </p>
      <DailyReads used={credits.data?.docReadsUsed} limit={credits.data?.docReadsLimit} />
      {error && <Notice tone="fail">{error}</Notice>}
      {upload.isPending && (
        <div className="panel panel-pad">
          <Working kind="company_doc" label={`Uploading and reading “${upload.variables?.file?.name}”`} />
        </div>
      )}

      {checklist.length === 0 && docs.length === 0 && (
        <EmptyState
          icon={FileText}
          title="No documents yet"
          actions={<Button variant="primary" icon={Upload} onClick={() => pick({ category: 'other', docType: 'custom' })}>Upload a document</Button>}
        >
          Upload your GST certificate, PAN, turnover certificate and completion certificates.
        </EmptyState>
      )}

      {checklist.map((cat) => {
        const items = cat.docs || [];
        const have = items.filter((d) => docs.some((x) => x.doc_type === d.doc_type)).length;
        return (
          <section key={cat.category} className="panel" aria-labelledby={`cat-${cat.category}`}>
            <div className="panel-head">
              <h2 id={`cat-${cat.category}`}>{CATEGORY_LABEL[cat.category] || cat.category_label}</h2>
              <span className="small faint num">{have} of {items.length} uploaded</span>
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
                        <span className="strong">{sentence(item.title)}</span>
                        {item.subtitle && <span className="xsmall faint">{item.subtitle}</span>}
                      </div>
                      <div className="row co-docrow-side">
                        {mandatory && !files.length && <span className="xsmall faint">Usually required</span>}
                        <RowStatus docs={files} mandatory={mandatory} />
                        <Button
                          size="sm"
                          icon={Upload}
                          loading={busy && !upload.variables?.replaceId}
                          disabled={upload.isPending}
                          onClick={() => pick({ category: cat.category, docType: item.doc_type })}
                        >
                          {files.length ? 'Add another' : 'Upload'}
                        </Button>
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
            <h2 id="cat-other">Other documents</h2>
            <Button size="sm" icon={Upload} disabled={upload.isPending} onClick={() => pick({ category: 'other', docType: 'custom' })}>
              Upload other
            </Button>
          </div>
          {others.length === 0 ? (
            <p className="panel-body small faint">Anything else tenders ask for, like a power of attorney or an affidavit.</p>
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
      toast('Deleted');
      onClose();
    } catch {
      // Shown below.
    }
  };
  return (
    <Dialog
      open
      onClose={onClose}
      title="Delete this document?"
      description={doc.filename}
      footer={(
        <>
          <Button variant="ghost" onClick={onClose}>Keep it</Button>
          <Button variant="danger" onClick={onDelete} loading={del.isPending}>Delete document</Button>
        </>
      )}
    >
      {del.isError ? (
        <Notice tone="fail">The document wasn’t deleted: {del.error?.message || 'the server didn’t respond.'} Try again.</Notice>
      ) : (
        <p className="small muted">
          The file is removed from BidBharo, along with details from it you have not confirmed. Details you confirmed stay.
        </p>
      )}
    </Dialog>
  );
}
