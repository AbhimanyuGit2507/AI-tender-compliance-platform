import { useCallback, useEffect, useId, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Upload, FileText, X, Circle } from 'lucide-react';
import { Button, Countdown, IconButton, Money, Notice, Steps, Working } from '../../ui';
import api from '../../services/api';
import { useTitle } from '../../lib/useTitle';
import { WELCOME_COPY } from '../../lib/site';
import PublicLayout from './PublicLayout';
import { saveGuestTender } from './guestTender';
import UnlockBrief from './UnlockBrief';
import './try.css';

const MAX_MB = 20; // matches backend trial.py MAX_FILE_BYTES
const MAX_BYTES = MAX_MB * 1024 * 1024;

const mb = (bytes) => `${(bytes / 1048576).toFixed(1)} MB`;

function waitText(secs) {
  if (!secs) return 'within 24 hours';
  if (secs < 3600) return `in about ${Math.max(1, Math.round(secs / 60))} minutes`;
  const h = Math.round(secs / 3600);
  return `in about ${h} hour${h === 1 ? '' : 's'}`;
}

function checkFile(file) {
  const isPdf = /\.pdf$/i.test(file.name) || /pdf/i.test(file.type || '');
  if (!isPdf) {
    return { title: 'This file isn’t a PDF.', text: 'Download the NIT as a PDF from the tender portal and choose that file.' };
  }
  if (file.size === 0) {
    return { title: 'This file is empty.', text: 'Download the NIT again from the portal and choose the new file.' };
  }
  if (file.size > MAX_BYTES) {
    return {
      title: `This PDF is ${mb(file.size)}. The limit is ${MAX_MB} MB.`,
      text: 'Upload only the NIT document, not the full tender package with drawings.',
    };
  }
  return null;
}

function describeError(err) {
  const raw = typeof err?.message === 'string' && !err.message.includes('[object') ? err.message : '';
  if (err?.isTrialExhausted) {
    return { kind: 'exhausted', title: 'You’ve used the free read on this device.', text: 'With a free account, your first read every day is free.' };
  }
  if (['ai_unavailable', 'analysis_failed'].includes(err?.code) || /^analysis failed$/i.test(raw)) {
    return { title: 'We couldn’t read it just now.', text: 'The problem is on our side, not in your PDF. Your free read is still available. Try again in a few minutes.' };
  }
  if (/failed to fetch|networkerror|load failed/i.test(raw)) {
    return { title: 'Couldn’t reach BidBharo.', text: 'Check your internet connection and try again.' };
  }
  if (/too large|maximum allowed size/i.test(raw)) {
    return { title: 'This PDF is too large.', text: `${raw} Upload only the NIT document, not the full tender package.` };
  }
  if (/only pdf/i.test(raw)) {
    return { title: 'This file isn’t a PDF.', text: 'Download the NIT as a PDF from the tender portal and choose that file.' };
  }
  return {
    title: 'We couldn’t read this PDF.',
    text: 'It may be a scan with no readable text. Download the text PDF from the portal (one where you can select words) and try again.',
  };
}

function toRequirements(r) {
  const list = r.requirements || r.key_requirements || [];
  return list
    .map((x) => (typeof x === 'string'
      ? { text: x }
      : { text: x.text || x.requirement || x.label || x.title, page: x.page ?? x.page_number, clause: x.clause }))
    .filter((x) => x.text)
    .slice(0, 8);
}

function Result({ result, file }) {
  const title = result.tender_title || result.title || result.work_name || result.filename || file?.name;
  const closing = result.closing_date || result.bid_submission_end || result.closing_at;
  const value = result.estimated_value ?? result.tender_value;
  const emd = result.emd_amount ?? result.emd;
  const facts = [
    ['Authority', result.authority || result.organisation || result.department],
    ['Tender ID', result.tender_ref || result.nit_number || result.tender_id_portal],
    ['Closing', closing ? <Countdown key="c" at={closing} showWhen /> : null],
    ['Estimated value', value != null ? <Money key="v" value={value} /> : null],
    ['EMD', emd != null ? <Money key="e" value={emd} /> : null],
    ['Pages', result.page_count || null],
  ].filter(([, v]) => v);
  const reqs = toRequirements(result);
  const risks = (result.key_risks || []).filter((x) => typeof x === 'string').slice(0, 4);
  const carries = Boolean((result.tender_id || result.id) && result.anon_session_id);

  return (
    <section className="panel pub-result" aria-labelledby="result-title">
      <div className="panel-body stack">
        <div className="stack-sm">
          <p className="small muted">Tender read</p>
          <h2 id="result-title">{title}</h2>
          {result.summary && <p className="muted">{result.summary}</p>}
        </div>

        {carries && (
          <UnlockBrief
            tenderId={result.tender_id || result.id}
            anonSessionId={result.anon_session_id}
            title={title}
          />
        )}

        {facts.length > 0 && (
          <dl className="pub-facts">
            {facts.map(([k, v]) => (
              <div key={k}><dt>{k}</dt><dd>{v}</dd></div>
            ))}
          </dl>
        )}

        {reqs.length > 0 && (
          <div className="stack-sm">
            <h3>Main requirements</h3>
            <p className="small muted">We don’t know your company yet, so these aren’t marked as met or not met.</p>
            <ul className="pub-reqs">
              {reqs.map((q) => (
                <li key={q.text}>
                  <Circle aria-hidden="true" />
                  <span className="grow">{q.text}</span>
                  {q.page != null && <span className="pub-page-ref">p. {q.page}{q.clause ? ` · cl. ${q.clause}` : ''}</span>}
                </li>
              ))}
            </ul>
          </div>
        )}

        {risks.length > 0 && (
          <div className="stack-sm">
            <h3>Points to check before you bid</h3>
            <ul className="pub-reqs">
              {risks.map((r) => (
                <li key={r}><Circle aria-hidden="true" /><span className="grow">{r}</span></li>
              ))}
            </ul>
          </div>
        )}
      </div>
      <div className="pub-result-cta">
        <p className="small">
          {carries
            ? 'Next: add your turnover and past works, and BidBharo checks each rule above against them.'
            : `Create a free account, then upload this NIT again. ${WELCOME_COPY}.`}
        </p>
        <div className="row">
          <Link to="/signup?from=trial" className="btn btn-primary">Check if you qualify</Link>
          <Link to="/login?from=trial" className="btn btn-ghost">I have an account</Link>
        </div>
      </div>
    </section>
  );
}

export default function Try() {
  useTitle('Check a tender free');
  const inputRef = useRef(null);
  const hintId = useId();
  const [quota, setQuota] = useState(null);
  const [file, setFile] = useState(null);
  const [phase, setPhase] = useState('pick'); // pick | reading | done | failed
  const [error, setError] = useState(null);
  const [result, setResult] = useState(null);
  const [dragging, setDragging] = useState(false);

  const loadQuota = useCallback(() => {
    api.getTrialStatus().then(setQuota).catch(() => setQuota({ available: true }));
  }, []);

  useEffect(() => { loadQuota(); }, [loadQuota]);

  const exhausted = quota?.available === false;

  function choose(f) {
    if (!f) return;
    const problem = checkFile(f);
    setError(problem);
    setFile(problem ? null : f);
    setPhase('pick');
  }

  function reset() {
    setFile(null);
    setError(null);
    setResult(null);
    setPhase('pick');
    if (inputRef.current) inputRef.current.value = '';
  }

  async function run() {
    if (!file) return;
    setPhase('reading');
    setError(null);
    try {
      const data = await api.submitGuestTrial(file);
      const title = data.tender_title || data.title || data.filename || file.name;
      saveGuestTender({ id: data.tender_id || data.id, trialId: data.trial_id, anonSessionId: data.anon_session_id, title });
      setResult(data);
      setPhase('done');
    } catch (err) {
      setError(describeError(err));
      setPhase('failed');
      loadQuota();
    }
  }

  const readState = phase === 'reading' ? 'active' : phase === 'done' ? 'done' : phase === 'failed' ? 'failed' : 'waiting';
  const steps = file && [
    { label: `File checked: PDF, ${mb(file.size)}`, state: 'done' },
    { label: 'Reading the tender', state: readState },
    { label: 'Listing the main requirements', state: phase === 'done' ? 'done' : 'waiting' },
  ];

  return (
    <PublicLayout>
      <div className="pub-wrap pub-page pub-narrow">
        <header className="pub-page-head">
          <h1>Check a tender free</h1>
          <p className="pub-lead">
            Upload a NIT PDF. We list the work, authority, key dates, EMD and the main requirements, with page numbers. No account needed.
          </p>
        </header>

        <div className="stack">
          {quota === null ? (
            <p className="small muted" aria-live="polite">Checking your free read…</p>
          ) : exhausted && phase !== 'done' && error?.kind !== 'exhausted' ? (
            <Notice tone="warn" action={<Link to="/signup?from=trial" className="btn btn-primary btn-sm">Create free account</Link>}>
              <strong>You’ve used the free read on this device.</strong> The next one is available {waitText(quota.reset_in_seconds)}. With a free account, your first read every day is free.
            </Notice>
          ) : phase !== 'done' && !exhausted ? (
            <p className="small muted">One free tender read on this device every 24 hours. Yours is available now.</p>
          ) : null}

          {phase !== 'done' && (
            <>
              {phase !== 'reading' && !file && (
                <>
                  <button
                    type="button"
                    className={`dropzone pub-drop${dragging ? ' dragging' : ''}`}
                    aria-describedby={hintId}
                    disabled={exhausted}
                    onClick={() => inputRef.current?.click()}
                    onDragOver={(e) => { e.preventDefault(); if (!exhausted) setDragging(true); }}
                    onDragLeave={() => setDragging(false)}
                    onDrop={(e) => {
                      e.preventDefault();
                      setDragging(false);
                      if (!exhausted) choose(e.dataTransfer.files?.[0]);
                    }}
                  >
                    <Upload aria-hidden="true" />
                    <span className="strong">Choose the NIT PDF</span>
                    <span id={hintId} className="small muted">or drop it here · PDF only, up to {MAX_MB} MB</span>
                  </button>
                  <input
                    ref={inputRef}
                    type="file"
                    accept="application/pdf,.pdf"
                    className="visually-hidden"
                    tabIndex={-1}
                    aria-hidden="true"
                    onChange={(e) => choose(e.target.files?.[0])}
                  />
                </>
              )}

              {file && (
                <div className="stack">
                  <ul className="file-list">
                    <li>
                      <FileText aria-hidden="true" />
                      <span className="grow">{file.name}</span>
                      <span className="faint small nowrap">{mb(file.size)}</span>
                      {phase !== 'reading' && <IconButton label="Remove file" icon={X} onClick={reset} />}
                    </li>
                  </ul>
                  {phase !== 'pick' && <Steps steps={steps} />}
                  {phase === 'reading' && (
                    <Working kind="trial" label="Reading the tender and listing its requirements" note="Long tenders can take a minute or two. Keep this tab open." />
                  )}
                  {phase === 'pick' && (
                    <div className="row">
                      <Button variant="primary" size="lg" cost={0} onClick={run} disabled={exhausted}>Read this tender</Button>
                    </div>
                  )}
                </div>
              )}

              {error && (
                <Notice
                  tone="fail"
                  action={error.kind === 'exhausted'
                    ? <Link to="/signup?from=trial" className="btn btn-primary btn-sm">Create free account</Link>
                    : <Button size="sm" onClick={reset}>Choose another file</Button>}
                >
                  <strong>{error.title}</strong> {error.text}
                </Notice>
              )}
            </>
          )}

          {phase === 'done' && result && <Result result={result} file={file} />}

          {phase === 'pick' && !file && (
            <ol className="try-steps" aria-label="How the free check works">
              <li><strong>Upload the NIT.</strong><span className="small muted">Text PDF, up to {MAX_MB} MB.</span></li>
              <li><strong>See the read on screen.</strong><span className="small muted">Authority, dates, EMD and requirements, each with its page.</span></li>
              <li><strong>Download the brief.</strong><span className="small muted">A Word file for your team. One email, no password.</span></li>
            </ol>
          )}
        </div>
      </div>
    </PublicLayout>
  );
}
