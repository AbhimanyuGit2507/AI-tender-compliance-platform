import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, Navigate, useSearchParams } from 'react-router-dom';
import { Search, Building2, MapPin, ExternalLink, ChevronDown, Check, X, FileSearch, BellPlus } from 'lucide-react';
import { SavedSearches } from './find/SavedSearches';
import { AlertEditor } from './alerts/AlertEditor';
import { Badge, Button, Countdown, EmptyState, ErrorState, Money, Notice, SkeletonList, VerdictStamp } from '../ui';
import { useDiscoveryFeed, useUnlockedTenders } from '../data/hooks';
import { useCan } from '../data/platform';
import { STATES } from '../lib/alerts';
import { formatINRShort, titleCaseSlug } from '../lib/format';
import { useTitle } from '../lib/useTitle';
import { useShell } from '../app/shellContext';
import './screens.css';
import './platform.css';

const CATEGORIES = [
  ['', 'All types'],
  ['works', 'Works'],
  ['goods', 'Goods'],
  ['services', 'Services'],
  ['consultancy', 'Consultancy'],
];
const CLOSING = [
  ['', 'Any closing date'],
  ['3', 'Closes in 3 days'],
  ['7', 'Closes in 7 days'],
  ['30', 'Closes in 30 days'],
];
const VALUES = [
  ['', 'Any value'],
  ['0-5000000', 'Up to ₹50 L'],
  ['5000000-20000000', '₹50 L – ₹2 Cr'],
  ['20000000-100000000', '₹2 Cr – ₹10 Cr'],
  ['100000000-', 'Above ₹10 Cr'],
];
const SORTS = [
  ['', 'Best match'],
  ['closing', 'Closing soonest'],
  ['newest', 'Newest'],
  ['value', 'Highest value'],
];

const DEFAULTS = { q: '', state: '', category: 'works', closing: '', value: '', sort: '', fit: '' };

function useFilters() {
  const [params, setParams] = useSearchParams();
  const filters = useMemo(() => {
    const f = { ...DEFAULTS };
    for (const k of Object.keys(DEFAULTS)) if (params.has(k)) f[k] = params.get(k);
    return f;
  }, [params]);
  const setFilter = (k, v) => {
    const next = new URLSearchParams(params);
    if (v === DEFAULTS[k]) next.delete(k);
    else next.set(k, v);
    setParams(next, { replace: true });
  };
  const reset = () => setParams(new URLSearchParams(), { replace: true });
  const apply = (saved) => {
    const next = new URLSearchParams();
    for (const k of Object.keys(DEFAULTS)) {
      if (k === 'sort') continue;
      const v = String(saved?.[k] ?? DEFAULTS[k]);
      if (v !== DEFAULTS[k]) next.set(k, v); // '' is kept for category: it means "all types"
    }
    setParams(next, { replace: true });
  };
  return { filters, setFilter, reset, apply };
}

/** Emails link to an alert as /find?alert=<id> (or "new"). */
export default function FindPage() {
  const alert = useSearchParams()[0].get('alert');
  return alert ? <Navigate to={`/alerts?edit=${encodeURIComponent(alert)}`} replace /> : <Find />;
}

function Find() {
  useTitle('Find tenders');
  const { openAddTender } = useShell();
  const can = useCan();
  const { filters, setFilter, reset, apply } = useFilters();
  const [saveOpen, setSaveOpen] = useState(false);
  const [q, setQ] = useState(filters.q);

  // What is being typed stays in the box: only words that came from elsewhere (an alert, the back button) replace it.
  const sent = useRef(filters.q);
  useEffect(() => {
    if (filters.q === sent.current) return;
    sent.current = filters.q;
    setQ(filters.q);
  }, [filters.q]);
  const search = () => {
    if (q.trim() === filters.q) return;
    sent.current = q.trim();
    setFilter('q', q.trim());
  };
  // The latest one, so that a filter chosen while the timer runs is not put back.
  const latest = useRef(search);
  useEffect(() => { latest.current = search; });
  useEffect(() => {
    const id = setTimeout(() => latest.current(), 400);
    return () => clearTimeout(id);
  }, [q]);
  const clear = () => { setQ(''); reset(); };

  const [minValue, maxValue] = filters.value ? filters.value.split('-') : ['', ''];
  const apiFilters = {
    q: filters.q,
    state: filters.state,
    category: filters.category,
    closingWithinDays: filters.closing,
    minValue,
    maxValue,
    sort: filters.sort,
    qualifiedOnly: filters.fit === '1',
  };
  const feed = useDiscoveryFeed(apiFilters);
  const first = feed.data?.pages?.[0];
  // New tenders push others onto the next page while someone reads: each is shown once.
  const items = [...new Map((feed.data?.pages || []).flatMap((p) => p.feed || []).map((t) => [t.external_id, t])).values()];
  const changed = Object.keys(DEFAULTS).some((k) => filters[k] !== DEFAULTS[k]);

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <p>Open government tenders from CPPP, GeM and state portals. Browsing and reading a listing are free.</p>
        </div>
        {can.edit && <Button icon={BellPlus} onClick={() => setSaveOpen(true)}>Alert me</Button>}
      </div>

      <div className="stack">
        <form className="input-affix" role="search" onSubmit={(e) => { e.preventDefault(); search(); }}>
          <Search aria-hidden="true" />
          <input
            className="input"
            type="search"
            placeholder="Search by work, department or tender ID"
            aria-label="Search tenders"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </form>

        <div className="filters" aria-label="Filters">
          <FilterSelect label="State" value={filters.state} onChange={(v) => setFilter('state', v)}
            options={[['', 'All states'], ...STATES.map((s) => [s, titleCaseSlug(s)])]} />
          <FilterSelect label="Type" value={filters.category} onChange={(v) => setFilter('category', v)} options={CATEGORIES} />
          <FilterSelect label="Closing" value={filters.closing} onChange={(v) => setFilter('closing', v)} options={CLOSING} />
          <FilterSelect label="Value" value={filters.value} onChange={(v) => setFilter('value', v)} options={VALUES} />
          <button
            type="button"
            className="chip-toggle"
            aria-pressed={filters.fit === '1'}
            onClick={() => setFilter('fit', filters.fit === '1' ? '' : '1')}
          >
            {filters.fit === '1' && <Check aria-hidden="true" />}Only ones I likely qualify for
          </button>
          <div className="grow" />
          <FilterSelect label="Sort" value={filters.sort} onChange={(v) => setFilter('sort', v)} options={SORTS} />
          {changed && <button type="button" className="link-btn" onClick={clear}>Clear filters</button>}
        </div>

        <SavedSearches current={filters} onApply={(f) => { setQ(f.q || ''); apply(f); }} />
        <Downloaded />
        {saveOpen && <AlertEditor alert={{ filters }} onClose={() => setSaveOpen(false)} />}

        {first && first.profile_complete === false && (
          <Notice tone="info" action={<Button as={Link} to="/company/details" size="sm">Add what’s missing</Button>}>
            With your turnover and completed works, we can show which tenders you likely qualify for.
          </Notice>
        )}

        {feed.isLoading ? (
          <SkeletonList rows={6} h={96} />
        ) : feed.isError ? (
          feed.error?.code === 'feed_not_connected' ? (
            <EmptyState icon={FileSearch} title="Live tenders aren’t connected yet" actions={can.edit && <Button variant="primary" onClick={openAddTender}>Upload a tender</Button>}>
              No search will show results until the tender feed is switched on. Download the NIT from the portal and upload it here.
            </EmptyState>
          ) : feed.error?.status === 503 ? (
            <ErrorState title="Open tenders aren’t available right now." error={{ message: 'The tender feed is not responding. You can still upload a tender PDF.' }} onRetry={feed.refetch} />
          ) : (
            <ErrorState error={feed.error} onRetry={feed.refetch} />
          )
        ) : items.length === 0 && feed.hasNextPage ? (
          <EmptyState icon={FileSearch} title="None of these look like a fit so far"
            actions={<><Button variant="primary" onClick={() => feed.fetchNextPage()} loading={feed.isFetchingNextPage}>Check more tenders</Button><Button onClick={() => setFilter('fit', '')}>Show all tenders</Button></>}>
            We compared the first {feed.data.pages.length === 1 ? 'page' : `${feed.data.pages.length} pages`} of {first.total_count?.toLocaleString('en-IN')} open tenders with your turnover and works. There are more to check.
          </EmptyState>
        ) : items.length === 0 ? (
          <EmptyState icon={FileSearch} title="No open tenders match these filters" actions={changed && <Button onClick={clear}>Clear filters</Button>}>
            Try another state, a wider closing date, or fewer words in the search.
          </EmptyState>
        ) : (
          <>
            <p className="small muted" aria-live="polite">
              {first.total_count?.toLocaleString('en-IN')} open tenders
              {typeof first.qualified_count === 'number' && first.profile_complete !== false && ` · ${first.qualified_count} on this page look like a fit`}
            </p>
            <div className="panel ledger">
              {items.map((t) => <FeedRow key={t.external_id} t={t} />)}
            </div>
            <p className="small faint">
              Tender listings from <a href="https://indiatendersregister.com" target="_blank" rel="noreferrer">India Tenders Register</a>.
              Always confirm dates, fees and EMD on the tender portal before you bid.
            </p>
            {feed.hasNextPage && (
              <div className="row row-center">
                <Button onClick={() => feed.fetchNextPage()} loading={feed.isFetchingNextPage}>Show more tenders</Button>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}

function Downloaded() {
  const mine = useUnlockedTenders().data?.tenders || [];
  if (!mine.length) return null;
  return (
    <details className="downloaded">
      <summary>Tenders you downloaded ({mine.length})</summary>
      <ul>{mine.map((t) => <li key={t.irn}><Link to={`/find/${encodeURIComponent(t.irn)}`}>{t.title}</Link></li>)}</ul>
    </details>
  );
}

function FilterSelect({ label, value, onChange, options }) {
  return (
    <select className="select" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
    </select>
  );
}

function FeedRow({ t }) {
  const [open, setOpen] = useState(false);
  const q = t.qualification || {};
  const page = `/find/${encodeURIComponent(t.external_id)}`;

  return (
    <article className="t-row">
      <div>
        <h3 className="t-title"><Link to={page}>{t.title}</Link></h3>
        <div className="t-meta">
          <Countdown at={t.closing_at} />
          {t.authority && <span><Building2 aria-hidden="true" />{t.authority}</span>}
          {(t.district || t.state) && <span><MapPin aria-hidden="true" />{[t.district, titleCaseSlug(t.state)].filter(Boolean).join(', ')}</span>}
          {t.emd_inr ? <span>EMD {formatINRShort(t.emd_inr)}</span> : null}
          {t.portal && <span className="faint">{t.portal}{t.portal_tender_id ? ` ${t.portal_tender_id}` : ''}</span>}
        </div>
        {q.verdict && q.verdict !== 'NEEDS_PROFILE' && (
          <button type="button" className="link-btn small" aria-expanded={open} onClick={() => setOpen(!open)}>
            Why this verdict <ChevronDown aria-hidden="true" className={open ? 'rot-180' : ''} />
          </button>
        )}
      </div>
      <div className="t-side">
        <span className="t-money"><Money value={t.estimated_value_inr} fallback="Value not published" /></span>
        {q.verdict && q.verdict !== 'NEEDS_PROFILE' && (
          <span className="estimate" title="Free estimate from the tender summary only. Read the tender and check eligibility for the verified result.">
            <span className="estimate-tag">Estimate</span>
            <VerdictStamp verdict={q.verdict} size="sm" />
          </span>
        )}
        <div className="row">
          {t.source_url && (
            <a className="icon-btn" href={t.source_url} target="_blank" rel="noreferrer" aria-label="View this tender on India Tenders Register">
              <ExternalLink aria-hidden="true" />
            </a>
          )}
          <Button as={Link} to={page} size="sm" variant="primary">View tender</Button>
        </div>
      </div>
      {open && <WhyPanel q={q} />}
    </article>
  );
}

function Check2({ ok }) {
  return ok ? <Badge tone="pass" icon={Check}>Meets</Badge> : <Badge tone="fail" icon={X}>Short</Badge>;
}

function WhyPanel({ q }) {
  const tc = q.turnover_check;
  const sw = q.similar_work_check;
  const emd = q.emd_check;
  return (
    <div className="why why-inline">
      {tc && (
        <div className="why-item stack-sm">
          <div className="row-between">Turnover <Check2 ok={tc.passes} /></div>
          <p className="muted">Your average {formatINRShort(tc.company_avg_inr) || '₹0'}. Usually needed: {formatINRShort(tc.required_min_inr)} (30% of value).</p>
        </div>
      )}
      {sw && (
        <div className="why-item stack-sm">
          <div className="row-between">Similar work <Check2 ok={sw.passes} /></div>
          <p className="muted">Your largest work {formatINRShort(sw.best_work_inr) || 'not added'}. Needed: {formatINRShort(sw.threshold_inr)}{sw.rule_triggered ? ` (${sw.rule_triggered})` : ''}.</p>
        </div>
      )}
      {emd && (
        <div className="why-item stack-sm">
          <div className="row-between">EMD {formatINRShort(emd.emd_inr)}</div>
          <p className="muted">{emd.exempt === true ? 'You are likely exempt as an MSE.' : emd.exempt === false ? 'You will need to pay this.' : 'Check the tender for MSE exemption.'}</p>
        </div>
      )}
      <p className="small faint span-all">
        <span className="estimate-tag">Free estimate</span> {q.basis} This uses the portal summary, not the full NIT or your papers.
        The verified check reads every clause of the full tender against your company papers.
      </p>
    </div>
  );
}
