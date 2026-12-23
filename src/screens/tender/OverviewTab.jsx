import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useInstruments } from '../../data/phase2';
import { InstrumentDialog } from '../instruments/InstrumentDialog';
import { AlertTriangle, FileText, Languages } from 'lucide-react';
import { Notice, Term, useToast } from '../../ui';
import { formatDateTime, formatINRShort } from '../../lib/format';
import { useOpenPage } from './pdfContext';
import { CitationChip } from './CitationChip';
import api from '../../services/api';

const NF = <span className="not-found">Not found in document</span>;

export function PageChip({ page, text }) {
  const open = useOpenPage();
  if (!page) return null;
  return (
    <button type="button" className="page-chip" onClick={() => open(page, text)} aria-label={`Open page ${page}`}>
      <FileText aria-hidden="true" />p. {page}
    </button>
  );
}

const val = (v) => (v === null || v === undefined || v === '' ? NF : v);
const money = (v) => (v ? formatINRShort(v) : NF);
const when = (v) => (v ? (/\d{4}-\d{2}-\d{2}/.test(v) ? formatDateTime(v) : v) : NF);

/** Verified source for a key fact (summary.citations from ingestion); renders nothing for legacy tenders. */
function FactCite({ c }) {
  if (!c || typeof c !== 'object') return null;
  return <CitationChip page={c.page_number} clause={c.clause_ref} snippet={c.source_snippet} status={c.status} />;
}

/** What the notice left unclear about a fact (summary.fact_notes): rival amounts, two closing times. */
function FactNote({ text }) {
  return text ? <span className="small muted" style={{ display: 'block' }}>{text}</span> : null;
}

/** How much of the document was read. Silence here would make a partial read look complete. */
export function Coverage({ c }) {
  if (!c?.pages_total || c.pages_read >= c.pages_total) return null;
  const missed = Array.isArray(c.pages_unreadable) ? c.pages_unreadable : [];
  return (
    <Notice tone="warn">
      <span className="strong">We read {c.pages_read} of {c.pages_total} pages.</span>{' '}
      {missed.length > 0 && `Check ${missed.length === 1 ? 'page' : 'pages'} ${missed.slice(0, 12).join(', ')}${missed.length > 12 ? ` and ${missed.length - 12} more` : ''} yourself. `}
      A clause on a page we couldn’t read is not in this summary or in your eligibility check.
    </Notice>
  );
}

export function OverviewTab({ t }) {
  const s = t.summary;
  const cites = s.citations && typeof s.citations === 'object' ? s.citations : {};
  const amended = s.corrigendum_values || {};
  const note = (key, column = key) => (amended[column] ? undefined : s.fact_notes?.[key]);
  const orUnclear = (value, text, show) => (!value && text ? 'Check the notice' : show(value));
  const [lang, setLang] = useState('en');
  const [localized, setLocalized] = useState(() => (s.localized && typeof s.localized === 'object' ? s.localized : {}));
  const [translating, setTranslating] = useState(false);
  const { toast } = useToast();

  const scope = lang === 'en' ? (s.detailed_scope || s.summary) : (localized[lang]?.scope || s.detailed_scope || s.summary);
  const flags = lang === 'en'
    ? (Array.isArray(s.red_flags) ? s.red_flags : [])
    : (Array.isArray(localized[lang]?.red_flags) ? localized[lang].red_flags : (Array.isArray(s.red_flags) ? s.red_flags : []));
  const docs = Array.isArray(s.key_documents_required) ? s.key_documents_required : [];
  const cover = t.evaluationType
    ? /two|2/i.test(t.evaluationType) ? 'Two cover (technical, then price)' : /single|1/i.test(t.evaluationType) ? 'Single cover' : t.evaluationType
    : null;

  const switchLang = async (next) => {
    setLang(next);
    if (next === 'en' || localized[next]) return;
    setTranslating(true);
    try {
      const res = await api.translateTenderSummary(t.id, next);
      setLocalized((prev) => ({ ...prev, [next]: { scope: res.scope, red_flags: res.red_flags } }));
    } catch (e) {
      setLang('en');
      toast(e.message, 'error');
    } finally {
      setTranslating(false);
    }
  };

  return (
    <div className="ov-grid">
      <div className="stack">
        <Coverage c={s.read_coverage} />
        <section className="panel">
          <div className="panel-head">
            <h2>What the work is</h2>
            <div className="row" role="group" aria-label="Summary language" style={{ gap: 6 }}>
              <Languages size={14} aria-hidden="true" />
              {[
                ['en', 'EN'],
                ['hi', 'हिन्दी'],
                ['hinglish', 'Hinglish'],
              ].map(([code, label]) => (
                <button
                  key={code}
                  type="button"
                  className={`chip-toggle${lang === code ? ' is-on' : ''}`}
                  aria-pressed={lang === code}
                  disabled={translating}
                  onClick={() => switchLang(code)}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          <div className="panel-body">
            {translating && <p className="xsmall muted mb-2">Translating summary…</p>}
            {scope ? <p className="prose">{scope}</p> : <p className="not-found">We couldn’t find a scope of work in this document.</p>}
            {s.location && !/^india$/i.test(s.location.trim()) && <p className="small muted mt-3">Location: {s.location}</p>}
          </div>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>Risks we found</h2>
            <span className="small muted">{flags.length || 'None'}</span>
          </div>
          {flags.length ? (
            <div>
              {flags.map((f, i) => {
                const text = typeof f === 'string' ? f : f.text || f.description || f.flag || f.title;
                const page = typeof f === 'object' ? f.page || f.page_number : null;
                return (
                  <div key={i} className="risk">
                    <AlertTriangle aria-hidden="true" />
                    <p className="grow small">{text}</p>
                    <PageChip page={page} text={typeof f === 'object' ? f.snippet : undefined} />
                  </div>
                );
              })}
            </div>
          ) : (
            <p className="panel-body small muted">No unusual clauses found. Still read the special conditions before you bid.</p>
          )}
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>Documents to submit</h2>
            <Link to={`/tenders/${t.id}/documents`} className="link-btn">See checklist</Link>
          </div>
          <p className="panel-body small">
            {docs.length ? `${docs.length} documents are listed in the tender.` : 'No document list found. Check the NIT’s “documents to be uploaded” section.'}
          </p>
        </section>
      </div>

      <div className="stack">
        <section className="panel">
          <div className="panel-head"><h2>Key dates</h2></div>
          <dl className="kv">
            <dt>Published</dt><dd>{when(s.publish_date)}</dd>
            <dt>Pre-bid meeting</dt><dd>{when(s.pre_bid_meeting_date)}<FactCite c={cites.pre_bid_meeting} /></dd>
            <dt>Bid closes</dt><dd>{orUnclear(t.closingAt || s.closing_date_text, note('closing_at'), when)}<FactCite c={cites.closing_at} /><FactNote text={note('closing_at')} /></dd>
            <dt>Bid opens</dt><dd>{when(s.bid_opening_date || s.opening_date)}<FactCite c={cites.bid_opening} /></dd>
          </dl>
        </section>

        <section className="panel">
          <div className="panel-head"><h2>Money</h2></div>
          <dl className="kv">
            <dt>Estimated value</dt><dd>{orUnclear(t.value, note('estimated_value', 'estimated_value_inr'), money)}<FactCite c={cites.estimated_value} /><FactNote text={note('estimated_value', 'estimated_value_inr')} /></dd>
            <dt><Term k="emd">EMD</Term></dt><dd>{orUnclear(t.emd, note('emd', 'emd_inr'), money)}<FactCite c={cites.emd} /> <EmdLink t={t} /><FactNote text={note('emd', 'emd_inr')} /></dd>
            <dt>Tender fee</dt><dd>{s.tender_fee_display || money(s.tender_fee_inr)}<FactCite c={cites.tender_fee} /><FactNote text={note('tender_fee', 'tender_fee_inr')} /></dd>
            <dt><Term k="pbg">Performance security</Term></dt><dd>{t.pbgPercent ? `${t.pbgPercent}% of contract value` : NF}<FactCite c={cites.pbg} /></dd>
          </dl>
        </section>

        <section className="panel">
          <div className="panel-head"><h2>Contract</h2></div>
          <dl className="kv">
            <dt>Period</dt><dd>{t.contractYears ? `${t.contractYears} ${t.contractYears === 1 ? 'year' : 'years'}` : NF}</dd>
            <dt><Term k="cover">Bid type</Term></dt><dd>{val(cover)}</dd>
            <dt>Bid valid for</dt><dd>{s.bid_validity_days ? `${s.bid_validity_days} days` : NF}</dd>
            <dt>Defect liability</dt><dd>{s.defect_liability_months ? `${s.defect_liability_months} months` : NF}</dd>
            <dt>Category</dt><dd>{val(s.tender_category)}</dd>
          </dl>
        </section>
      </div>
    </div>
  );
}

/** "Record EMD paid" or the existing record's status, so the deposit is tracked until it comes back. */
function EmdLink({ t }) {
  const [open, setOpen] = useState(false);
  const recs = useInstruments({ tender_id: t.id });
  if (recs.isError) return null;
  const emd = (recs.data || []).find((r) => r.kind === 'emd' || r.kind === 'bsd');
  return (
    <>
      {emd ? (
        <Link to="/instruments" className="link-btn small">Recorded</Link>
      ) : (
        <button type="button" className="link-btn small" onClick={() => setOpen(true)}>Record EMD paid</button>
      )}
      {open && <InstrumentDialog open tenderId={t.id} defaultAmount={t.emd} onClose={() => setOpen(false)} />}
    </>
  );
}
