import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Building2, ExternalLink, FileSearch, Lock, MapPin, Search } from 'lucide-react';
import { Button, Countdown, EmptyState, ErrorState, Money, Notice, SkeletonList } from '../../ui';
import api from '../../services/api';
import { useAuth } from '../../context/AuthContext';
import { formatINRShort, titleCaseSlug } from '../../lib/format';
import { useTitle } from '../../lib/useTitle';
import QuickAuthModal from '../../components/auth/QuickAuthModal';
import PublicLayout from './PublicLayout';
import '../screens.css';

const STATES = [
  'andaman-and-nicobar-islands', 'andhra-pradesh', 'arunachal-pradesh', 'assam', 'bihar', 'chandigarh',
  'chhattisgarh', 'dadra-and-nagar-haveli-and-daman-and-diu', 'delhi', 'goa', 'gujarat', 'haryana',
  'himachal-pradesh', 'jammu-and-kashmir', 'jharkhand', 'karnataka', 'kerala', 'ladakh', 'lakshadweep',
  'madhya-pradesh', 'maharashtra', 'manipur', 'meghalaya', 'mizoram', 'nagaland', 'odisha', 'puducherry',
  'punjab', 'rajasthan', 'sikkim', 'tamil-nadu', 'telangana', 'tripura', 'uttar-pradesh', 'uttarakhand',
  'west-bengal',
];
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
  ['', 'Newest & relevant'],
  ['closing', 'Closing soonest'],
  ['newest', 'Newest'],
  ['value', 'Highest value'],
];

const DEFAULTS = { q: '', state: '', category: 'works', closing: '', value: '', sort: '' };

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
  return { filters, setFilter, reset };
}

export default function Explore() {
  useTitle('Find live tenders');
  const navigate = useNavigate();
  const { isAuthenticated } = useAuth();
  const { filters, setFilter, reset } = useFilters();
  const [q, setQ] = useState(filters.q);
  const [items, setItems] = useState([]);
  const [meta, setMeta] = useState({ total: 0, page: 1, hasMore: false, maxGuestPage: 5, fallback: false, connected: true });
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState(null);
  const [authTarget, setAuthTarget] = useState(null); // { irn, title, mode }

  useEffect(() => setQ(filters.q), [filters.q]);
  useEffect(() => {
    const id = setTimeout(() => q !== filters.q && setFilter('q', q.trim()), 400);
    return () => clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);

  const [minValue, maxValue] = filters.value ? filters.value.split('-') : ['', ''];

  const fetchPage = async (pageNum, append = false) => {
    try {
      if (append) setLoadingMore(true);
      else setLoading(true);
      const res = await api.getPublicDiscoveryFeed({
        q: filters.q,
        state: filters.state,
        category: filters.category,
        closingWithinDays: filters.closing,
        minValue,
        maxValue,
        sort: filters.sort,
        page: pageNum,
      });
      setItems((prev) => (append ? [...prev, ...(res?.feed || [])] : res?.feed || []));
      setMeta({
        total: res?.total_count || 0,
        page: res?.page || pageNum,
        hasMore: Boolean(res?.has_more),
        maxGuestPage: res?.max_guest_page || 5,
        fallback: Boolean(res?.cached_fallback),
        connected: res?.feed_connected !== false,
      });
      setError(null);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
      setLoadingMore(false);
    }
  };

  useEffect(() => {
    fetchPage(1, false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filters.q, filters.state, filters.category, filters.closing, filters.value, filters.sort]);

  const changed = Object.keys(DEFAULTS).some((k) => filters[k] !== DEFAULTS[k]);

  const handleReadClick = (tender) => {
    const targetPath = `/find/${encodeURIComponent(tender.external_id)}`;
    if (isAuthenticated) {
      navigate(targetPath);
      return;
    }
    setAuthTarget({ irn: tender.external_id, title: tender.title, nextPath: targetPath, mode: 'login' });
  };

  return (
    <PublicLayout>
      <div className="pub-wrap pub-page">
        <header className="pub-page-head">
          <h1>Find live tenders</h1>
          <p className="pub-lead">
            Browse open government tenders from CPPP, GeM and state portals. Sign in free to read a tender with AI, check eligibility, and download documents.
          </p>
        </header>

        <div className="stack">
          {!isAuthenticated ? (
            <Notice
              tone="info"
              action={
                <Button
                  size="sm"
                  variant="primary"
                  onClick={() => setAuthTarget({ irn: '', title: '', nextPath: '/find', mode: 'signup' })}
                >
                  Create free account
                </Button>
              }
            >
              Viewing listings is free for everyone. Sign in with Google or email to check which tenders fit your company and download tender documents.
            </Notice>
          ) : (
            <Notice
              tone="info"
              action={<Button as={Link} to="/find" size="sm" variant="primary">Open personalised feed</Button>}
            >
              You’re signed in. Open your personalised feed to see estimated eligibility against your Company Vault.
            </Notice>
          )}

          <form className="input-affix" role="search" onSubmit={(e) => { e.preventDefault(); setFilter('q', q.trim()); }}>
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
            <FilterSelect
              label="State"
              value={filters.state}
              onChange={(v) => setFilter('state', v)}
              options={[['', 'All states'], ...STATES.map((s) => [s, titleCaseSlug(s)])]}
            />
            <FilterSelect label="Type" value={filters.category} onChange={(v) => setFilter('category', v)} options={CATEGORIES} />
            <FilterSelect label="Closing" value={filters.closing} onChange={(v) => setFilter('closing', v)} options={CLOSING} />
            <FilterSelect label="Value" value={filters.value} onChange={(v) => setFilter('value', v)} options={VALUES} />
            <div className="grow" />
            <FilterSelect label="Sort" value={filters.sort} onChange={(v) => setFilter('sort', v)} options={SORTS} />
            {changed && <button type="button" className="link-btn" onClick={reset}>Clear filters</button>}
          </div>

          {loading ? (
            <SkeletonList rows={6} h={96} />
          ) : error ? (
            <ErrorState
              title="Live tenders aren’t available right now."
              error={error}
              onRetry={() => fetchPage(1, false)}
            />
          ) : items.length === 0 && !meta.connected ? (
            <EmptyState icon={FileSearch} title="Live tenders aren’t connected yet" actions={<Button as={Link} to="/try">Read a tender PDF free</Button>}>
              You can still upload a tender PDF and we will read it for you.
            </EmptyState>
          ) : items.length === 0 ? (
            <EmptyState
              icon={FileSearch}
              title="No open tenders match these filters"
              actions={changed && <Button onClick={reset}>Clear filters</Button>}
            >
              Try another state, a wider closing date, or fewer words in the search.
            </EmptyState>
          ) : (
            <>
              <p className="small muted" aria-live="polite">
                {meta.total.toLocaleString('en-IN')} open tenders
                {meta.fallback ? ' (showing recently cached listings)' : ''}
              </p>

              <div className="panel ledger">
                {items.map((t) => {
                  const detailPath = isAuthenticated
                    ? `/find/${encodeURIComponent(t.external_id)}`
                    : `/explore/${encodeURIComponent(t.external_id)}`;
                  return (
                    <article key={t.external_id} className="t-row">
                      <div>
                        <h2 className="t-title"><Link to={detailPath}>{t.title}</Link></h2>
                        <div className="t-meta">
                          <Countdown at={t.closing_at} />
                          {t.authority && <span><Building2 aria-hidden="true" />{t.authority}</span>}
                          {(t.district || t.state) && (
                            <span><MapPin aria-hidden="true" />{[t.district, titleCaseSlug(t.state)].filter(Boolean).join(', ')}</span>
                          )}
                          {t.emd_inr ? <span>EMD {formatINRShort(t.emd_inr)}</span> : null}
                          {t.portal && <span className="faint">{t.portal}{t.portal_tender_id ? ` ${t.portal_tender_id}` : ''}</span>}
                        </div>
                      </div>
                      <div className="t-side">
                        <span className="t-money"><Money value={t.estimated_value_inr} fallback="Value not published" /></span>
                        <div className="row">
                          {t.source_url && (
                            <a className="icon-btn" href={t.source_url} target="_blank" rel="noreferrer" aria-label="View source listing">
                              <ExternalLink aria-hidden="true" />
                            </a>
                          )}
                          <Button as={Link} to={detailPath} size="sm" variant="secondary">Details</Button>
                          <Button
                            size="sm"
                            variant="primary"
                            icon={isAuthenticated ? FileSearch : Lock}
                            onClick={() => handleReadClick(t)}
                          >
                            Read tender
                          </Button>
                        </div>
                      </div>
                    </article>
                  );
                })}
              </div>

              <div className="row row-center" style={{ gap: 12, flexWrap: 'wrap' }}>
                {meta.hasMore && (
                  <Button onClick={() => fetchPage(meta.page + 1, true)} loading={loadingMore}>
                    Show more tenders
                  </Button>
                )}
                {!isAuthenticated && meta.page >= meta.maxGuestPage && (
                  <Button
                    variant="primary"
                    onClick={() => setAuthTarget({ irn: '', title: '', nextPath: '/find', mode: 'signup' })}
                  >
                    Sign in free to browse all tenders
                  </Button>
                )}
              </div>

              <p className="small faint">
                Tender listings from <a href="https://indiatendersregister.com" target="_blank" rel="noreferrer">India Tenders Register</a>.
                Always confirm dates, fees and EMD on the tender portal before you bid.
              </p>
            </>
          )}
        </div>
      </div>

      <QuickAuthModal
        open={Boolean(authTarget)}
        onClose={() => setAuthTarget(null)}
        onSuccess={() => navigate(authTarget?.nextPath || '/find')}
        nextPath={authTarget?.nextPath || '/find'}
        tenderTitle={authTarget?.title || ''}
        defaultMode={authTarget?.mode || 'login'}
      />
    </PublicLayout>
  );
}

function FilterSelect({ label, value, onChange, options }) {
  return (
    <select className="select" aria-label={label} value={value} onChange={(e) => onChange(e.target.value)}>
      {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
    </select>
  );
}

