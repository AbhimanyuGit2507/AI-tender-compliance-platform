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
import { msg, tx } from '../lib/i18n';
import { useTitle } from '../lib/useTitle';
import { useShell } from '../app/shellContext';
import './screens.css';
import './platform.css';

const CATEGORIES = [
  ['', msg('All types')],
  ['works', msg('Works')],
  ['goods', msg('Goods')],
  ['services', msg('Services')],
  ['consultancy', msg('Consultancy')],
];
const CLOSING = [
  ['', msg('Any closing date')],
  ['3', msg('Closes in 3 days')],
  ['7', msg('Closes in 7 days')],
  ['30', msg('Closes in 30 days')],
];
const VALUES = [
  ['', msg('Any value')],
  ['0-5000000', msg('Up to ₹50 L')],
  ['5000000-20000000', '₹50 L – ₹2 Cr'],
  ['20000000-100000000', '₹2 Cr – ₹10 Cr'],
  ['100000000-', msg('Above ₹10 Cr')],
];
const SORTS = [
  ['', msg('Best match')],
  ['closing', msg('Closing soonest')],
  ['newest', msg('Newest')],
  ['value', msg('Highest value')],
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
  useTitle(tx('Find tenders'));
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
          <p>{tx('Open government tenders from CPPP, GeM and state portals. Browsing and reading a listing are free.')}</p>
        </div>
        {can.edit && <Button icon={BellPlus} onClick={() => setSaveOpen(true)}>{tx('Alert me')}</Button>}
      </div>

      <div className="stack">
        <form className="input-affix" role="search" onSubmit={(e) => { e.preventDefault(); search(); }}>
          <Search aria-hidden="true" />
          <input
            className="input"
            type="search"
            placeholder={tx('Search by work, department or tender ID')}
            aria-label={tx('Search tenders')}
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
        </form>

        <div className="filters" aria-label={tx('Filters')}>
          <FilterSelect label={tx('State')} value={filters.state} onChange={(v) => setFilter('state', v)}
            options={[['', msg('All states')], ...STATES.map((s) => [s, titleCaseSlug(s)])]} />
          <FilterSelect label={tx('Type')} value={filters.category} onChange={(v) => setFilter('category', v)} options={CATEGORIES} />
          <FilterSelect label={tx('Closing')} value={filters.closing} onChange={(v) => setFilter('closing', v)} options={CLOSING} />
          <FilterSelect label={tx('Value')} value={filters.value} onChange={(v) => setFilter('value', v)} options={VALUES} />
          <button
            type="button"
            className="chip-toggle"
            aria-pressed={filters.fit === '1'}
            onClick={() => setFilter('fit', filters.fit === '1' ? '' : '1')}
          >
            {filters.fit === '1' && <Check aria-hidden="true" />}{tx('Only ones I likely qualify for')}
          </button>
          <div className="grow" />
          <FilterSelect label={tx('Sort')} value={filters.sort} onChange={(v) => setFilter('sort', v)} options={SORTS} />
          {changed && <button type="button" className="link-btn" onClick={clear}>{tx('Clear filters')}</button>}
        </div>

        <SavedSearches current={filters} onApply={(f) => { setQ(f.q || ''); apply(f); }} />
        <Downloaded />
        {saveOpen && <AlertEditor alert={{ filters }} onClose={() => setSaveOpen(false)} />}

        {first && first.profile_complete === false && (
          <Notice tone="info" action={<Button as={Link} to="/company/details" size="sm">{tx('Add what’s missing')}</Button>}>
            {tx('With your turnover and completed works, we can show which tenders you likely qualify for.')}
          </Notice>
        )}

        {feed.isLoading ? (
          <SkeletonList rows={6} h={96} />
        ) : feed.isError ? (
          feed.error?.code === 'feed_not_connected' ? (
            <EmptyState icon={FileSearch} title={tx('Live tenders aren’t connected yet')} actions={can.edit && <Button variant="primary" onClick={openAddTender}>{tx('Upload a tender')}</Button>}>
              {tx('No search will show results until the tender feed is switched on. Download the NIT from the portal and upload it here.')}
            </EmptyState>
          ) : feed.error?.status === 503 ? (
            <ErrorState title={tx('Open tenders aren’t available right now.')} error={{ message: tx('The tender feed is not responding. You can still upload a tender PDF.') }} onRetry={feed.refetch} />
          ) : (
            <ErrorState error={feed.error} onRetry={feed.refetch} />
          )
        ) : items.length === 0 && feed.hasNextPage ? (
          <EmptyState icon={FileSearch} title={tx('None of these look like a fit so far')}
            actions={<><Button variant="primary" onClick={() => feed.fetchNextPage()} loading={feed.isFetchingNextPage}>{tx('Check more tenders')}</Button><Button onClick={() => setFilter('fit', '')}>{tx('Show all tenders')}</Button></>}>
            {tx(feed.data.pages.length === 1
              ? 'We compared the first page of {total} open tenders with your turnover and works. There are more to check.'
              : 'We compared the first {n} pages of {total} open tenders with your turnover and works. There are more to check.', { n: feed.data.pages.length, total: first.total_count?.toLocaleString('en-IN') })}
          </EmptyState>
        ) : items.length === 0 ? (
          <EmptyState icon={FileSearch} title={tx('No open tenders match these filters')} actions={changed && <Button onClick={clear}>{tx('Clear filters')}</Button>}>
            {tx('Try another state, a wider closing date, or fewer words in the search.')}
          </EmptyState>
        ) : (
          <>
            <p className="small muted" aria-live="polite">
              {tx('{n} open tenders', { n: first.total_count?.toLocaleString('en-IN') })}
              {typeof first.qualified_count === 'number' && first.profile_complete !== false && ` · ${tx('{n} on this page look like a fit', { n: first.qualified_count })}`}
            </p>
            <div className="panel ledger">
              {items.map((t) => <FeedRow key={t.external_id} t={t} />)}
            </div>
            <p className="small faint">
              {tx('Tender listings from {source}. Always confirm dates, fees and EMD on the tender portal before you bid.', { source: <a href="https://indiatendersregister.com" target="_blank" rel="noreferrer">India Tenders Register</a> })}
            </p>
            {feed.hasNextPage && (
              <div className="row row-center">
                <Button onClick={() => feed.fetchNextPage()} loading={feed.isFetchingNextPage}>{tx('Show more tenders')}</Button>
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
      <summary>{tx('Tenders you downloaded ({n})', { n: mine.length })}</summary>
      <ul>{mine.map((t) => <li key={t.irn}><Link to={`/find/${encodeURIComponent(t.irn)}`}>{t.title}</Link></li>)}</ul>
    </details>
  );
}

function FilterSelect({ label, value, onChange, options }) {
  return (
    <select className="select" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      {options.map(([v, l]) => <option key={v} value={v}>{tx(l)}</option>)}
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
        <h2 className="t-title"><Link to={page}>{t.title}</Link></h2>
        <div className="t-meta">
          <Countdown at={t.closing_at} />
          {t.authority && <span><Building2 aria-hidden="true" />{t.authority}</span>}
          {(t.district || t.state) && <span><MapPin aria-hidden="true" />{[t.district, titleCaseSlug(t.state)].filter(Boolean).join(', ')}</span>}
          {t.emd_inr ? <span>{tx('EMD')} {formatINRShort(t.emd_inr)}</span> : null}
          {t.portal && <span className="faint">{t.portal}{t.portal_tender_id ? ` ${t.portal_tender_id}` : ''}</span>}
        </div>
        {q.verdict && q.verdict !== 'NEEDS_PROFILE' && (
          <button type="button" className="link-btn small" aria-expanded={open} onClick={() => setOpen(!open)}>
            {tx('Why this verdict')} <ChevronDown aria-hidden="true" className={open ? 'rot-180' : ''} />
          </button>
        )}
      </div>
      <div className="t-side">
        <span className="t-money"><Money value={t.estimated_value_inr} fallback={tx('Value not published')} /></span>
        {q.verdict && q.verdict !== 'NEEDS_PROFILE' && (
          <span className="estimate" title={tx('Free estimate from the tender summary only. Read the tender and check eligibility for the verified result.')}>
            <span className="estimate-tag">{tx('Estimate')}</span>
            <VerdictStamp verdict={q.verdict} size="sm" />
          </span>
        )}
        <div className="row">
          {t.source_url && (
            <a className="icon-btn" href={t.source_url} target="_blank" rel="noreferrer" aria-label={tx('View this tender on India Tenders Register')}>
              <ExternalLink aria-hidden="true" />
            </a>
          )}
          <Button as={Link} to={page} size="sm" variant="primary">{tx('View tender')}</Button>
        </div>
      </div>
      {open && <WhyPanel q={q} />}
    </article>
  );
}

function Check2({ ok }) {
  return ok ? <Badge tone="pass" icon={Check}>{tx('Meets')}</Badge> : <Badge tone="fail" icon={X}>{tx('Short')}</Badge>;
}

function WhyPanel({ q }) {
  const tc = q.turnover_check;
  const sw = q.similar_work_check;
  const emd = q.emd_check;
  return (
    <div className="why why-inline">
      {tc && (
        <div className="why-item stack-sm">
          <div className="row-between">{tx('Turnover')} <Check2 ok={tc.passes} /></div>
          <p className="muted">{tx('Your average {average}. Usually needed: {needed} (30% of value).', { average: formatINRShort(tc.company_avg_inr) || '₹0', needed: formatINRShort(tc.required_min_inr) })}</p>
        </div>
      )}
      {sw && (
        <div className="why-item stack-sm">
          <div className="row-between">{tx('Similar work')} <Check2 ok={sw.passes} /></div>
          <p className="muted">{tx('Your largest work {largest}. Needed: {needed}.', { largest: formatINRShort(sw.best_work_inr) || tx('not added'), needed: `${formatINRShort(sw.threshold_inr) ?? ''}${sw.rule_triggered ? ` (${sw.rule_triggered})` : ''}` })}</p>
        </div>
      )}
      {emd && (
        <div className="why-item stack-sm">
          <div className="row-between">{tx('EMD')} {formatINRShort(emd.emd_inr)}</div>
          <p className="muted">{emd.exempt === true ? tx('You are likely exempt as an MSE.') : emd.exempt === false ? tx('You will need to pay this.') : tx('Check the tender for MSE exemption.')}</p>
        </div>
      )}
      <p className="small faint span-all">
        <span className="estimate-tag">{tx('Free estimate')}</span> {q.basis} {tx('This uses the portal summary, not the full NIT or your papers. The verified check reads every clause of the full tender against your company papers.')}
      </p>
    </div>
  );
}
