import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useInstruments } from '../../data/phase2';
import { InstrumentDialog } from '../instruments/InstrumentDialog';
import { AlertTriangle, FileText, Search } from 'lucide-react';
import { Button, Notice, Term, useToast } from '../../ui';
import { useLookAgain } from '../../data/hooks';
import { useCan } from '../../data/platform';
import { formatDateTime, formatINR, formatINRShort, noticeDate, periodOf } from '../../lib/format';
import { useOpenPage } from './pdfContext';
import { CitationChip } from './CitationChip';
import { Localized } from './Localized';
import { FileNotes, isFailed } from './FileNotes';
import { FindBox } from './FindBox';
import { AddFilesButton } from './AddFilesButton';
import { useTr } from '../../data/localized';
import { msg, tx } from '../../lib/i18n';

const NotFound = () => <span className="not-found">{tx('Not found')}</span>;
const NF = <NotFound />;

export function PageChip({ page, text, docId }) {
  const open = useOpenPage();
  if (!page) return null;
  return (
    <button type="button" className="page-chip" onClick={() => open(page, text, docId)} aria-label={tx('Open page {page}', { page })}>
      <FileText aria-hidden="true" />p. {page}
    </button>
  );
}

const val = (v) => (v === null || v === undefined || v === '' ? NF : v);
const money = (v) => (v ? formatINRShort(v) : NF);
const exact = (v) => (v ? formatINR(v) : NF); // what has to be paid
const when = (v) => (v ? (/\d{4}-\d{2}-\d{2}/.test(v) ? formatDateTime(v) : formatDateTime(noticeDate(v)) || v) : NF);
const PERIOD = { year: [msg('{n} year'), msg('{n} years')], month: [msg('{n} month'), msg('{n} months')], day: [msg('{n} day'), msg('{n} days')] };
const period = (years) => { const { unit, n } = periodOf(Number(years)); return tx(PERIOD[unit][n === 1 ? 0 : 1], { n }); };

/** The facts that can be blank, with the summary key of the notice's own words (services/second_look.py). */
const FACTS = [
  { key: 'closing_at', label: msg('Bid closes'), has: (t, s) => t.closingAt || s.closing_date_text },
  { key: 'estimated_value_inr', label: msg('Estimated value'), has: (t) => t.value },
  { key: 'emd_inr', label: msg('EMD'), has: (t) => t.emd != null },
  { key: 'tender_fee_inr', label: msg('Tender fee'), has: (t, s) => s.tender_fee_display || s.tender_fee_inr },
  { key: 'pbg_percent', label: msg('Performance security'), has: (t) => t.pbgPercent },
  { key: 'publish_date', label: msg('Published'), has: (t, s) => s.publish_date },
  { key: 'pre_bid_meeting_date', label: msg('Pre-bid meeting'), has: (t, s) => s.pre_bid_meeting_date },
  { key: 'bid_opening_date', label: msg('Bid opens'), has: (t, s) => s.bid_opening_date || s.opening_date },
  { key: 'contract_period_years', label: msg('Period'), has: (t) => t.contractYears },
  { key: 'evaluation_type', label: msg('Bid type'), has: (t) => t.evaluationType },
  { key: 'bid_validity_days', label: msg('Bid valid for'), has: (t, s) => s.bid_validity_days },
  { key: 'defect_liability_months', label: msg('Defect liability'), has: (t, s) => s.defect_liability_months },
];

/** What we did not find, why that can be, and the two things that help. A plain "not in the document" would be a guess. */
function Gaps({ t }) {
  const s = t.summary;
  const look = useLookAgain(t.id);
  const { toast } = useToast();
  const can = useCan();
  const gaps = FACTS.filter((f) => !f.has(t, s) && !s.stated?.[f.key] && !s.fact_notes?.[f.key.replace(/_inr$/, '')]);
  if (!gaps.length || !t.documents?.some((d) => d.status === 'done')) return null;
  const again = () => look.mutate(undefined, {
    onSuccess: (r) => toast(r.filled.length ? tx('Found {n} more. They are filled in now.', { n: r.filled.length }) : tx('Every page searched. Nothing more was found.'), r.filled.length ? 'success' : 'info'),
    onError: (e) => toast(e.message, 'error'),
  });
  return (
    <section className="panel panel-pad gaps" aria-labelledby="gaps-h">
      <h2 id="gaps-h">{tx('What we didn’t find')}</h2>
      <p className="small">{gaps.map((g) => tx(g.label)).join(', ')}</p>
      <p className="small muted">
        {s.looked
          ? tx('We searched every page we could read. These are often in another file of the tender, such as the general conditions.')
          : tx('This tender was read before we searched every page for these. Search again: it’s free.')}
      </p>
      {can.edit && <div className="row">
        {!s.looked && <Button size="sm" icon={Search} cost={0} loading={look.isPending} busyLabel={tx('Searching every page…')} onClick={again}>{tx('Search every page')}</Button>}
        <AddFilesButton tenderId={t.id} unlocked={t.unlocked} accept=".pdf,.docx" label={tx('Add another file')} variant={s.looked ? 'secondary' : 'ghost'} />
      </div>}
    </section>
  );
}

/** Verified source for a key fact (summary.citations from ingestion); renders nothing for legacy tenders. */
function FactCite({ c }) {
  if (!c || typeof c !== 'object') return null;
  return <CitationChip page={c.page_number} clause={c.clause_ref} snippet={c.source_snippet} status={c.status} docId={c.doc_id} />;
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
  // The notice's own words, where they do not fit a number: "Rs. 3,00,000/-" is no percentage, "45 days" no year.
  const said = (key) => s.stated?.[key] || null;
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
        <FindBox t={t} />
        <Coverage c={s.read_coverage} />
        <FileNotes t={t} only={isFailed} />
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
            <dt>{tx('Published')}</dt><dd>{when(s.publish_date || said('publish_date'))}<FactCite c={cites.publish_date} /></dd>
            <dt>{tx('Pre-bid meeting')}</dt><dd>{when(s.pre_bid_meeting_date || said('pre_bid_meeting_date'))}<FactCite c={cites.pre_bid_meeting} /></dd>
            <dt>{tx('Bid closes')}</dt><dd>{orUnclear(t.closingAt || s.closing_date_text, note('closing_at'), when)}<FactCite c={cites.closing_at} /><FactNote text={note('closing_at')} /></dd>
            <dt>{tx('Bid opens')}</dt><dd>{when(s.bid_opening_date || s.opening_date || said('bid_opening_date'))}<FactCite c={cites.bid_opening} /></dd>
          </dl>
        </section>

        <section className="panel">
          <div className="panel-head"><h2>{tx('Money')}</h2></div>
          <dl className="kv">
            <dt>{tx('Estimated value')}</dt><dd>{orUnclear(t.value, note('estimated_value', 'estimated_value_inr'), money)}<FactCite c={cites.estimated_value} /><FactNote text={note('estimated_value', 'estimated_value_inr')} /></dd>
            <dt><Term k="emd">{tx('EMD')}</Term></dt><dd>{t.emd === 0 ? tx('Nil') : orUnclear(t.emd, note('emd', 'emd_inr'), exact)}<FactCite c={cites.emd} /> <EmdLink t={t} /><FactNote text={note('emd', 'emd_inr')} /></dd>
            <dt>{tx('Tender fee')}</dt><dd>{s.tender_fee_display || (s.tender_fee_inr ? exact(s.tender_fee_inr) : val(said('tender_fee_inr')))}<FactCite c={cites.tender_fee} /><FactNote text={note('tender_fee', 'tender_fee_inr')} /></dd>
            <dt><Term k="pbg">{tx('Performance security')}</Term></dt><dd>{t.pbgPercent ? tx('{pbgPercent}% of contract value', { pbgPercent: t.pbgPercent }) : val(said('pbg_percent'))}<FactCite c={cites.pbg} /></dd>
          </dl>
        </section>

        <section className="panel">
          <div className="panel-head"><h2>{tx('Contract')}</h2></div>
          <dl className="kv">
            <dt>{tx('Period')}</dt><dd>{t.contractYears ? period(t.contractYears) : val(said('contract_period_years'))}<FactCite c={cites.contract_period} /></dd>
            <dt><Term k="cover">{tx('Bid type')}</Term></dt><dd>{val(cover)}<FactCite c={cites.evaluation_type} /></dd>
            <dt>{tx('Bid valid for')}</dt><dd>{s.bid_validity_days ? tx('{bid_validity_days} days', { bid_validity_days: s.bid_validity_days }) : val(said('bid_validity_days'))}<FactCite c={cites.bid_validity} /></dd>
            <dt>{tx('Defect liability')}</dt><dd>{s.defect_liability_months ? tx('{defect_liability_months} months', { defect_liability_months: s.defect_liability_months }) : val(said('defect_liability_months'))}<FactCite c={cites.defect_liability} /></dd>
            {s.tender_category && <><dt>{tx('Category')}</dt><dd>{s.tender_category}</dd></>}
          </dl>
        </section>
        <Gaps t={t} />
      </div>
    </div>
  );
}

/** "Record EMD paid" or the existing record's status, so the deposit is tracked until it comes back. */
function EmdLink({ t }) {
  const [open, setOpen] = useState(false);
  const can = useCan();
  const recs = useInstruments({ tender_id: t.id });
  if (recs.isError) return null;
  const emd = (recs.data || []).find((r) => r.kind === 'emd' || r.kind === 'bsd');
  return (
    <>
      {emd ? (
        <Link to="/instruments" className="link-btn small">{tx('Recorded')}</Link>
      ) : can.edit && (
        <button type="button" className="link-btn small" onClick={() => setOpen(true)}>{tx('Record EMD paid')}</button>
      )}
      {open && <InstrumentDialog open tenderId={t.id} defaultAmount={t.emd} onClose={() => setOpen(false)} />}
    </>
  );
}
