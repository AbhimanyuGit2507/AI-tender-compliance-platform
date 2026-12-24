import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useInstruments } from '../../data/phase2';
import { InstrumentDialog } from '../instruments/InstrumentDialog';
import { AlertTriangle, FileText } from 'lucide-react';
import { Notice, Term } from '../../ui';
import { formatDateTime, formatINRShort } from '../../lib/format';
import { useOpenPage } from './pdfContext';
import { CitationChip } from './CitationChip';
import { Localized } from './Localized';
import { useTr } from '../../data/localized';
import { tx } from '../../lib/i18n';

const NotFound = () => <span className="not-found">{tx('Not found in document')}</span>;
const NF = <NotFound />;

export function PageChip({ page, text }) {
  const open = useOpenPage();
  if (!page) return null;
  return (
    <button type="button" className="page-chip" onClick={() => open(page, text)} aria-label={tx('Open page {page}', { page })}>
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
  const tr = useTr();
  return text ? <span className="small muted" style={{ display: 'block' }}>{tr(text)}</span> : null;
}

/** How much of the document was read. Silence here would make a partial read look complete. */
export function Coverage({ c }) {
  if (!c?.pages_total || c.pages_read >= c.pages_total) return null;
  const missed = Array.isArray(c.pages_unreadable) ? c.pages_unreadable : [];
  return (
    <Notice tone="warn">
      <span className="strong">{tx('We read {pages_read} of {pages_total} pages.', { pages_read: c.pages_read, pages_total: c.pages_total })}</span>{' '}
      {missed.length > 0 && `${tx(missed.length === 1 ? 'Check page {pages} yourself.' : missed.length > 12 ? 'Check pages {pages} and {more} more yourself.' : 'Check pages {pages} yourself.', { pages: missed.slice(0, 12).join(', '), more: missed.length - 12 })} `}
      {tx('A clause on a page we couldn’t read is not in this summary or in your eligibility check.')}
    </Notice>
  );
}

export function OverviewTab({ t }) {
  const s = t.summary;
  const sig = JSON.stringify([s.detailed_scope || s.summary, s.red_flags, s.fact_notes]);
  return <Localized id={t.id} part="overview" sig={sig}><Overview t={t} /></Localized>;
}

function Overview({ t }) {
  const tr = useTr();
  const s = t.summary;
  const cites = s.citations && typeof s.citations === 'object' ? s.citations : {};
  const amended = s.corrigendum_values || {};
  const note = (key, column = key) => (amended[column] ? undefined : s.fact_notes?.[key]);
  const orUnclear = (value, text, show) => (!value && text ? tx('Check the notice') : show(value));
  const scope = s.detailed_scope || s.summary;
  const flags = Array.isArray(s.red_flags) ? s.red_flags : [];
  const docs = Array.isArray(s.key_documents_required) ? s.key_documents_required : [];
  const cover = t.evaluationType
    ? /two|2/i.test(t.evaluationType) ? tx('Two cover (technical, then price)') : /single|1/i.test(t.evaluationType) ? tx('Single cover') : t.evaluationType
    : null;

  return (
    <div className="ov-grid">
      <div className="stack">
        <Coverage c={s.read_coverage} />
        <section className="panel">
          <div className="panel-head">
            <h2>{tx('What the work is')}</h2>
          </div>
          <div className="panel-body">
            {scope ? <p className="prose">{tr(scope)}</p> : <p className="not-found">{tx('We couldn’t find a scope of work in this document.')}</p>}
            {s.location && !/^india$/i.test(s.location.trim()) && <p className="small muted mt-3">{tx('Location: {location}', { location: s.location })}</p>}
          </div>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>{tx('Risks we found')}</h2>
            <span className="small muted">{flags.length || tx('None')}</span>
          </div>
          {flags.length ? (
            <div>
              {flags.map((f, i) => {
                const text = typeof f === 'string' ? f : f.text || f.description || f.flag || f.title;
                const page = typeof f === 'object' ? f.page || f.page_number : null;
                return (
                  <div key={i} className="risk">
                    <AlertTriangle aria-hidden="true" />
                    <p className="grow small">{tr(text)}</p>
                    <PageChip page={page} text={typeof f === 'object' ? f.snippet : undefined} />
                  </div>
                );
              })}
            </div>
          ) : (
            <p className="panel-body small muted">{tx('No unusual clauses found. Still read the special conditions before you bid.')}</p>
          )}
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>{tx('Documents to submit')}</h2>
            <Link to={`/tenders/${t.id}/documents`} className="link-btn">{tx('See checklist')}</Link>
          </div>
          <p className="panel-body small">
            {docs.length ? tx('{docs} documents are listed in the tender.', { docs: docs.length }) : tx('No document list found. Check the NIT’s “documents to be uploaded” section.')}
          </p>
        </section>
      </div>

      <div className="stack">
        <section className="panel">
          <div className="panel-head"><h2>{tx('Key dates')}</h2></div>
          <dl className="kv">
            <dt>{tx('Published')}</dt><dd>{when(s.publish_date)}</dd>
            <dt>{tx('Pre-bid meeting')}</dt><dd>{when(s.pre_bid_meeting_date)}<FactCite c={cites.pre_bid_meeting} /></dd>
            <dt>{tx('Bid closes')}</dt><dd>{orUnclear(t.closingAt || s.closing_date_text, note('closing_at'), when)}<FactCite c={cites.closing_at} /><FactNote text={note('closing_at')} /></dd>
            <dt>{tx('Bid opens')}</dt><dd>{when(s.bid_opening_date || s.opening_date)}<FactCite c={cites.bid_opening} /></dd>
          </dl>
        </section>

        <section className="panel">
          <div className="panel-head"><h2>{tx('Money')}</h2></div>
          <dl className="kv">
            <dt>{tx('Estimated value')}</dt><dd>{orUnclear(t.value, note('estimated_value', 'estimated_value_inr'), money)}<FactCite c={cites.estimated_value} /><FactNote text={note('estimated_value', 'estimated_value_inr')} /></dd>
            <dt><Term k="emd">{tx('EMD')}</Term></dt><dd>{orUnclear(t.emd, note('emd', 'emd_inr'), money)}<FactCite c={cites.emd} /> <EmdLink t={t} /><FactNote text={note('emd', 'emd_inr')} /></dd>
            <dt>{tx('Tender fee')}</dt><dd>{s.tender_fee_display || money(s.tender_fee_inr)}<FactCite c={cites.tender_fee} /><FactNote text={note('tender_fee', 'tender_fee_inr')} /></dd>
            <dt><Term k="pbg">{tx('Performance security')}</Term></dt><dd>{t.pbgPercent ? tx('{pbgPercent}% of contract value', { pbgPercent: t.pbgPercent }) : NF}<FactCite c={cites.pbg} /></dd>
          </dl>
        </section>

        <section className="panel">
          <div className="panel-head"><h2>{tx('Contract')}</h2></div>
          <dl className="kv">
            <dt>{tx('Period')}</dt><dd>{t.contractYears ? tx(t.contractYears === 1 ? '{n} year' : '{n} years', { n: t.contractYears }) : NF}</dd>
            <dt><Term k="cover">{tx('Bid type')}</Term></dt><dd>{val(cover)}</dd>
            <dt>{tx('Bid valid for')}</dt><dd>{s.bid_validity_days ? tx('{bid_validity_days} days', { bid_validity_days: s.bid_validity_days }) : NF}</dd>
            <dt>{tx('Defect liability')}</dt><dd>{s.defect_liability_months ? tx('{defect_liability_months} months', { defect_liability_months: s.defect_liability_months }) : NF}</dd>
            <dt>{tx('Category')}</dt><dd>{val(s.tender_category)}</dd>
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
        <Link to="/instruments" className="link-btn small">{tx('Recorded')}</Link>
      ) : (
        <button type="button" className="link-btn small" onClick={() => setOpen(true)}>{tx('Record EMD paid')}</button>
      )}
      {open && <InstrumentDialog open tenderId={t.id} defaultAmount={t.emd} onClose={() => setOpen(false)} />}
    </>
  );
}
