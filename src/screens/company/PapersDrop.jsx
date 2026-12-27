import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertCircle, Check, FileText, UploadCloud } from 'lucide-react';
import { Button, Notice, Thinking } from '../../ui';
import { useCompanyDocuments } from '../../data/hooks';
import { useUploadCompanyDoc } from '../../data/company';
import { useCompanyChanged, usePendingFacts } from '../../data/verdict';
import { tx, txCount } from '../../lib/i18n';

const MAX_MB = 25;
const ACCEPT = '.pdf,.docx,.png,.jpg,.jpeg,.webp';
const AT_ONCE = 2;

/** What a paper turned out to be, as people call it. */
export const paperKind = (type) => ({
  gst_cert: tx('GST certificate'),
  pan_card: tx('PAN card'),
  incorporation_cert: tx('Incorporation papers or partnership deed'),
  msme_udyam: tx('Udyam certificate'),
  audited_balance_sheet: tx('Balance sheet or income tax return'),
  ca_turnover_cert: tx('Turnover certificate'),
  net_worth_cert: tx('Net worth certificate'),
  solvency_cert: tx('Solvency certificate'),
  work_order: tx('Work order'),
  completion_cert: tx('Completion certificate'),
  similar_work_summary: tx('List of works in hand'),
  iso_cert: tx('ISO certificate'),
  contractor_license: tx('Contractor registration'),
  epf_esic: tx('EPF, ESIC or labour registration'),
}[type] || tx('Other paper'));

function Row({ item, doc, found }) {
  const status = doc?.analysis_status || item.status;
  const reading = ['sending', 'waiting', 'processing', 'queued', 'pending'].includes(status);
  const bad = ['error', 'failed', 'tender'].includes(status);
  return (
    <li>
      {bad ? <AlertCircle className="text-warn" aria-hidden="true" /> : reading ? <FileText aria-hidden="true" /> : <Check className="text-pass" aria-hidden="true" />}
      <span className="grow">{item.name}</span>
      <span className="xsmall muted">
        {status === 'waiting' && tx('Next')}
        {status === 'sending' && <Thinking label={tx('Uploading…')} />}
        {reading && !['waiting', 'sending'].includes(status) && <Thinking label={tx('Reading…')} />}
        {status === 'error' && <span className="text-warn">{item.error}</span>}
        {status === 'failed' && tx('Kept, but we couldn’t read it')}
        {status === 'tender' && tx('This looks like a tender. Use “Add tender” for it.')}
        {!reading && !bad && `${paperKind(doc?.doc_type)}${found ? ` · ${tx('{count} to check', { count: txCount(found, 'detail') })}` : ''}`}
      </span>
    </li>
  );
}

/** All the company papers in one go. We sort them and read them; nothing counts until the user says it is correct. */
export function PapersDrop({ showCheckLink = false }) {
  const input = useRef(null);
  const [dragging, setDragging] = useState(false);
  const [items, setItems] = useState([]);
  const [limit, setLimit] = useState(null);
  const upload = useUploadCompanyDoc();
  const docs = useCompanyDocuments();
  const pending = usePendingFacts();
  const changed = useCompanyChanged();
  const list = Array.isArray(docs.data) ? docs.data : [];
  const facts = Array.isArray(pending.data) ? pending.data : [];
  const queue = useRef([]);
  const running = useRef(0);

  // Read in the background on the server: when one is done, its details are there to be checked.
  const reading = list.filter((d) => d.analysis_status === 'processing').length;
  const before = useRef(reading);
  useEffect(() => {
    if (reading < before.current) changed();
    before.current = reading;
  }, [reading]); // eslint-disable-line react-hooks/exhaustive-deps

  const set = (key, patch) => setItems((all) => all.map((i) => (i.key === key ? { ...i, ...patch } : i)));

  const next = async () => {
    if (running.current >= AT_ONCE) return;
    const job = queue.current.shift();
    if (!job) return;
    running.current += 1;
    set(job.key, { status: 'sending' });
    try {
      const doc = await upload.mutateAsync({ file: job.file, category: 'other', docType: 'auto', later: true });
      set(job.key, { status: doc?.analysis_status || 'processing', docId: doc?.id });
    } catch (err) {
      if (err?.status === 429 || err?.code === 'daily_limit') {
        const left = [job, ...queue.current.splice(0)];
        setLimit(err.message);
        left.forEach((j) => set(j.key, { status: 'error', error: tx('Not added') }));
      } else set(job.key, { status: 'error', error: err?.message || tx('Not added') });
    } finally {
      running.current -= 1;
      next();
    }
  };

  const add = (files) => {
    setLimit(null);
    const fresh = Array.from(files || []).map((file) => {
      const ok = ACCEPT.split(',').some((e) => file.name.toLowerCase().endsWith(e));
      const error = !ok ? tx('Use PDF, Word, JPG or PNG') : file.size > MAX_MB * 1024 * 1024 ? tx('Larger than {max} MB', { max: MAX_MB }) : null;
      return { key: `${file.name}-${file.size}-${Math.random()}`, name: file.name, file, status: error ? 'error' : 'waiting', error };
    });
    setItems((all) => [...all, ...fresh]);
    queue.current.push(...fresh.filter((f) => !f.error));
    for (let i = 0; i < AT_ONCE; i += 1) next();
  };

  const toCheck = facts.length;
  // Sent earlier, or from another page, and still being read.
  const others = list.filter((d) => d.analysis_status === 'processing' && !items.some((i) => i.docId === d.id));
  return (
    <div className="stack-sm">
      <button
        type="button"
        className={`dropzone co-drop${dragging ? ' dragging' : ''}`}
        onClick={() => input.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); add(e.dataTransfer.files); }}
      >
        <UploadCloud aria-hidden="true" />
        <span className="strong">{tx('Add all your company papers at once')}</span>
        <span className="faint small">{tx('GST, PAN, Udyam, turnover, completion certificates. Scans and photos are fine. We sort and read them.')}</span>
      </button>
      <input ref={input} type="file" accept={ACCEPT} multiple hidden aria-label={tx('Company papers')} onChange={(e) => { add(e.target.files); e.target.value = ''; }} />
      {limit && <Notice tone="warn">{limit}</Notice>}
      {items.length + others.length > 0 && (
        <ul className="file-list co-papers" aria-label={tx('Company papers')}>
          {others.map((d) => <Row key={d.id} item={{ name: d.filename }} doc={d} found={0} />)}
          {items.map((i) => (
            <Row key={i.key} item={i} doc={list.find((d) => d.id === i.docId)} found={facts.filter((f) => f.document_id && f.document_id === i.docId).length} />
          ))}
        </ul>
      )}
      {showCheckLink && toCheck > 0 && (
        <Notice action={<Button as={Link} to="/company/details" size="sm" variant="primary">{tx('Check them')}</Button>}>
          {tx('We found {count} in your papers. They count once you say they are correct.', { count: txCount(toCheck, 'detail') })}
        </Notice>
      )}
    </div>
  );
}
