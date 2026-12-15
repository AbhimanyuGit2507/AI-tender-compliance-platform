import { useState, useEffect, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Search,
  Filter,
  CheckCircle2,
  AlertTriangle,
  XCircle,
  ArrowRight,
  Building2,
  Clock,
  ShieldCheck,
  Sparkles,
  RefreshCw,
  ExternalLink,
  ChevronDown,
  ChevronUp,
  MapPin,
  CircleHelp,
} from 'lucide-react';
import api from '../services/api';

const STATES = [
  'andhra-pradesh', 'assam', 'bihar', 'chhattisgarh', 'delhi', 'goa', 'gujarat', 'haryana',
  'himachal-pradesh', 'jammu-and-kashmir', 'jharkhand', 'karnataka', 'kerala', 'madhya-pradesh',
  'maharashtra', 'odisha', 'punjab', 'rajasthan', 'tamil-nadu', 'telangana', 'uttar-pradesh',
  'uttarakhand', 'west-bengal',
];
const CATEGORIES = [
  { id: 'all', label: 'All types' },
  { id: 'works', label: 'Works' },
  { id: 'goods', label: 'Goods' },
  { id: 'services', label: 'Services' },
  { id: 'consultancy', label: 'Consultancy' },
];
const CLOSING = [
  { id: '', label: 'Any closing date' },
  { id: '3', label: 'Closing in 3 days' },
  { id: '7', label: 'Closing in 7 days' },
  { id: '30', label: 'Closing in 30 days' },
];
const SORTS = [
  { id: '', label: 'Best match' },
  { id: 'closing', label: 'Closing soonest' },
  { id: 'newest', label: 'Newest' },
  { id: 'value', label: 'Highest value' },
];

const DEFAULT_FILTERS = { q: '', state: '', category: 'works', closingWithinDays: '', sort: '', mse: false, qualifiedOnly: false };

const VERDICT_STYLE = {
  QUALIFIED: { label: 'Likely eligible', color: 'var(--color-success)', bg: 'var(--color-success-subtle)', Icon: CheckCircle2 },
  NEEDS_REVIEW: { label: 'Check clauses', color: 'var(--color-warning)', bg: 'var(--color-warning-subtle)', Icon: AlertTriangle },
  DISQUALIFIED: { label: 'Likely not eligible', color: 'var(--color-critical)', bg: 'var(--color-critical-subtle)', Icon: XCircle },
  NEEDS_PROFILE: { label: 'Complete vault', color: 'var(--color-text-secondary)', bg: 'var(--color-surface-2)', Icon: CircleHelp },
};

function formatInr(val) {
  if (val === null || val === undefined) return 'Not published';
  if (val >= 1e7) return `₹${(val / 1e7).toFixed(2)} Cr`;
  if (val >= 1e5) return `₹${(val / 1e5).toFixed(2)} L`;
  return `₹${Math.round(val).toLocaleString('en-IN')}`;
}

function closingLabel(iso) {
  if (!iso) return 'Closing date not published';
  const close = new Date(iso);
  const days = Math.ceil((close - Date.now()) / 86400000);
  const when = close.toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  if (days < 0) return `Closed ${when}`;
  if (days === 0) return `Closes today, ${when}`;
  return `Closes in ${days} day${days === 1 ? '' : 's'} (${when})`;
}

const titleCase = (slug) => (slug || '').split('-').map(w => w.charAt(0).toUpperCase() + w.slice(1)).join(' ');

const pill = (active) => ({
  padding: '7px 12px',
  borderRadius: 'var(--radius-md)',
  border: '1px solid var(--color-border)',
  background: active ? 'var(--color-blue)' : 'var(--color-bg)',
  color: active ? '#ffffff' : 'var(--color-text-primary)',
  fontSize: 13,
  fontWeight: 500,
});

function CheckRow({ label, passes, detail }) {
  const color = passes === true ? 'var(--color-success)' : passes === false ? 'var(--color-critical)' : 'var(--color-text-secondary)';
  const text = passes === true ? 'PASS' : passes === false ? 'FAIL' : 'CHECK';
  return (
    <div style={{ background: 'var(--color-surface)', padding: '12px 14px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, fontWeight: 700 }}>
        <span style={{ color: 'var(--color-text-primary)' }}>{label}</span>
        <span style={{ color }}>{text}</span>
      </div>
      <div style={{ fontSize: 12, color: 'var(--color-text-secondary)', marginTop: 4 }}>{detail}</div>
    </div>
  );
}

export function TenderDiscovery() {
  const navigate = useNavigate();
  const [filters, setFilters] = useState(DEFAULT_FILTERS);
  const [feed, setFeed] = useState([]);
  const [meta, setMeta] = useState({ total: 0, page: 1, hasMore: false, qualified: 0, profileComplete: true });
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState('');
  const [importingId, setImportingId] = useState(null);
  const [expanded, setExpanded] = useState({});

  const setFilter = (key, value) => setFilters(prev => ({ ...prev, [key]: value }));

  const load = useCallback(async (page = 1) => {
    if (page === 1) setLoading(true);
    else setLoadingMore(true);
    setError('');
    try {
      const data = await api.getDiscoveryFeed({ ...filters, page });
      setFeed(prev => (page === 1 ? data.feed : [...prev, ...data.feed]));
      setMeta(prev => ({
        total: data.total_count,
        page: data.page,
        hasMore: data.has_more,
        qualified: page === 1 ? data.qualified_count : prev.qualified + data.qualified_count,
        profileComplete: data.profile_complete,
      }));
    } catch (err) {
      setError(err.message || 'Could not load tenders.');
      if (page === 1) setFeed([]);
    } finally {
      setLoading(false);
      setLoadingMore(false);
    }
  }, [filters]);

  useEffect(() => {
    const timer = setTimeout(() => load(1), 350);
    return () => clearTimeout(timer);
  }, [load]);

  const handleImport = async (tender) => {
    setImportingId(tender.external_id);
    setError('');
    try {
      const res = await api.importDiscoveryTender(tender.external_id);
      navigate(res.redirect_url || `/workspace/${res.tender_id}`);
    } catch (err) {
      setError(err.message || 'Import failed.');
    } finally {
      setImportingId(null);
    }
  };

  const resetFilters = () => setFilters(DEFAULT_FILTERS);

  return (
    <div className="page-content" style={{ maxWidth: 1280, margin: '0 auto', padding: '24px 28px' }}>
      {/* ── Header ─────────────────────────────────────────────── */}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', gap: 16, marginBottom: 20, flexWrap: 'wrap' }}>
        <div>
          <div style={{ display: 'inline-flex', alignItems: 'center', gap: 6, color: 'var(--color-blue)', fontSize: 12, fontWeight: 700, marginBottom: 6 }}>
            <Sparkles size={13} /> LIVE TENDERS · CPPP, GeM, IREPS & STATE PORTALS
          </div>
          <h1 style={{ fontSize: 26, fontWeight: 800, color: 'var(--color-text-primary)', margin: 0 }}>Find Tenders</h1>
          <p style={{ color: 'var(--color-text-secondary)', fontSize: 14, margin: '6px 0 0', maxWidth: 720 }}>
            Open government tenders, checked against your Company Vault. Eligibility here is an estimate from standard
            CPWD norms; the exact check runs on the tender documents after you open it.
          </p>
        </div>
        <div style={{ display: 'flex', gap: 10 }}>
          <button onClick={() => navigate('/vault')} style={{ ...pill(false), display: 'inline-flex', alignItems: 'center', gap: 6, fontWeight: 600 }}>
            <ShieldCheck size={15} color="var(--color-blue)" /> Company Vault
          </button>
          <button onClick={() => load(1)} disabled={loading} style={{ ...pill(false), display: 'inline-flex', alignItems: 'center', gap: 6, fontWeight: 600 }}>
            <RefreshCw size={14} className={loading ? 'spin' : ''} /> Refresh
          </button>
        </div>
      </div>

      {!meta.profileComplete && !loading && (
        <div style={{ background: 'var(--color-warning-subtle)', border: '1px solid var(--color-warning-border)', borderRadius: 'var(--radius-lg)', padding: '12px 16px', marginBottom: 16, display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, flexWrap: 'wrap' }}>
          <span style={{ fontSize: 13, color: 'var(--color-text-primary)' }}>
            Add your last 3 years' turnover and completed projects to see which tenders you qualify for.
          </span>
          <button onClick={() => navigate('/vault')} style={{ ...pill(true), fontWeight: 700 }}>Complete vault</button>
        </div>
      )}

      {/* ── Filters ────────────────────────────────────────────── */}
      <div style={{ background: 'var(--color-surface)', border: '1px solid var(--color-border)', borderRadius: 'var(--radius-lg)', padding: '16px 20px', marginBottom: 16, display: 'flex', flexDirection: 'column', gap: 12 }}>
        <div style={{ position: 'relative', display: 'flex', alignItems: 'center' }}>
          <Search size={17} style={{ position: 'absolute', left: 14, color: 'var(--color-text-tertiary)' }} aria-hidden="true" />
          <input
            type="search"
            aria-label="Search tenders"
            placeholder="Search by work, department, place or tender ID (e.g. road repair Nashik)"
            value={filters.q}
            onChange={(e) => setFilter('q', e.target.value)}
            style={{ width: '100%', padding: '10px 14px 10px 42px', borderRadius: 'var(--radius-md)', border: '1px solid var(--color-border)', background: 'var(--color-bg)', fontSize: 14, color: 'var(--color-text-primary)' }}
          />
        </div>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
          <select aria-label="State" value={filters.state} onChange={(e) => setFilter('state', e.target.value)} style={pill(false)}>
            <option value="">All states</option>
            {STATES.map(s => <option key={s} value={s}>{titleCase(s)}</option>)}
          </select>
          <select aria-label="Tender type" value={filters.category} onChange={(e) => setFilter('category', e.target.value)} style={pill(false)}>
            {CATEGORIES.map(c => <option key={c.id} value={c.id}>{c.label}</option>)}
          </select>
          <select aria-label="Closing date" value={filters.closingWithinDays} onChange={(e) => setFilter('closingWithinDays', e.target.value)} style={pill(false)}>
            {CLOSING.map(c => <option key={c.id} value={c.id}>{c.label}</option>)}
          </select>
          <select aria-label="Sort" value={filters.sort} onChange={(e) => setFilter('sort', e.target.value)} style={pill(false)}>
            {SORTS.map(s => <option key={s.id} value={s.id}>{s.label}</option>)}
          </select>
          <label style={{ ...pill(filters.mse), display: 'inline-flex', alignItems: 'center', gap: 6, cursor: 'pointer' }}>
            <input type="checkbox" checked={filters.mse} onChange={(e) => setFilter('mse', e.target.checked)} /> MSE preference
          </label>
          <label style={{ ...pill(filters.qualifiedOnly), display: 'inline-flex', alignItems: 'center', gap: 6, cursor: 'pointer' }}>
            <input type="checkbox" checked={filters.qualifiedOnly} onChange={(e) => setFilter('qualifiedOnly', e.target.checked)} /> Only likely eligible
          </label>
          <span style={{ marginLeft: 'auto', fontSize: 13, color: 'var(--color-text-secondary)' }}>
            {loading ? 'Searching…' : `${meta.total.toLocaleString('en-IN')} open tenders · ${meta.qualified} likely eligible so far`}
          </span>
        </div>
      </div>

      {error && (
        <div role="alert" style={{ background: 'var(--color-critical-subtle)', color: 'var(--color-critical)', border: '1px solid var(--color-critical-border)', borderRadius: 'var(--radius-md)', padding: '10px 14px', fontSize: 13, marginBottom: 16 }}>
          {error}
        </div>
      )}

      {/* ── Results ────────────────────────────────────────────── */}
      {loading ? (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {[1, 2, 3].map(i => (
            <div key={i} style={{ height: 150, background: 'var(--color-surface)', borderRadius: 'var(--radius-lg)', border: '1px solid var(--color-border)', opacity: 0.6, animation: 'pulse 1.5s infinite' }} />
          ))}
        </div>
      ) : feed.length === 0 && !error ? (
        <div style={{ background: 'var(--color-surface)', border: '1px dashed var(--color-border)', borderRadius: 'var(--radius-lg)', padding: '48px 24px', textAlign: 'center' }}>
          <Filter size={36} color="var(--color-text-tertiary)" style={{ margin: '0 auto 12px' }} />
          <h3 style={{ fontSize: 16, fontWeight: 700, color: 'var(--color-text-primary)' }}>No open tenders match these filters</h3>
          <p style={{ fontSize: 13, color: 'var(--color-text-secondary)', margin: '6px 0 16px' }}>Try a broader keyword, another state, or turn off "Only likely eligible".</p>
          <button onClick={resetFilters} style={{ ...pill(true), fontWeight: 600 }}>Reset filters</button>
        </div>
      ) : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {feed.map(tender => {
            const q = tender.qualification || {};
            const v = VERDICT_STYLE[q.verdict] || VERDICT_STYLE.NEEDS_REVIEW;
            const isOpen = !!expanded[tender.external_id];
            const isImporting = importingId === tender.external_id;
            return (
              <article key={tender.external_id} style={{ background: 'var(--color-surface)', borderRadius: 'var(--radius-lg)', border: '1px solid var(--color-border)', boxShadow: 'var(--shadow-sm)', overflow: 'hidden' }}>
                <div style={{ padding: '16px 20px', display: 'flex', justifyContent: 'space-between', gap: 16, flexWrap: 'wrap' }}>
                  <div style={{ flex: 1, minWidth: 280 }}>
                    <div style={{ display: 'flex', gap: 8, fontSize: 12, color: 'var(--color-text-secondary)', marginBottom: 6, flexWrap: 'wrap' }}>
                      <strong style={{ color: 'var(--color-text-primary)' }}>{tender.portal || 'Portal'}</strong>
                      {tender.portal_tender_id && <span>· {tender.portal_tender_id}</span>}
                      {tender.category && <span>· {titleCase(tender.category)}</span>}
                    </div>
                    <h3 style={{ fontSize: 16, fontWeight: 700, color: 'var(--color-text-primary)', margin: '0 0 8px', lineHeight: 1.35 }}>{tender.title}</h3>
                    <div style={{ display: 'flex', gap: 16, fontSize: 13, color: 'var(--color-text-secondary)', flexWrap: 'wrap' }}>
                      {tender.authority && <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}><Building2 size={14} />{tender.authority}</span>}
                      <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}><Clock size={14} />{closingLabel(tender.closing_at)}</span>
                      {tender.state && <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}><MapPin size={14} />{[tender.district, titleCase(tender.state)].filter(Boolean).join(', ')}</span>}
                    </div>
                  </div>
                  <div style={{ textAlign: 'right', minWidth: 150 }}>
                    <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6, padding: '5px 11px', borderRadius: 20, fontSize: 12, fontWeight: 700, color: v.color, background: v.bg }}>
                      <v.Icon size={14} /> {v.label}
                    </span>
                    <div style={{ fontSize: 15, fontWeight: 800, color: 'var(--color-text-primary)', marginTop: 8 }}>{formatInr(tender.estimated_value_inr)}</div>
                    <div style={{ fontSize: 12, color: 'var(--color-text-secondary)' }}>EMD {formatInr(tender.emd_inr)}</div>
                  </div>
                </div>

                <div style={{ padding: '10px 20px', background: 'var(--color-surface-2)', borderTop: '1px solid var(--color-border)', display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
                  <div style={{ display: 'flex', gap: 14, alignItems: 'center' }}>
                    <button onClick={() => setExpanded(p => ({ ...p, [tender.external_id]: !isOpen }))} aria-expanded={isOpen} style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 12, fontWeight: 600, color: 'var(--color-text-secondary)' }}>
                      Why this verdict {isOpen ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
                    </button>
                    {tender.source_url && (
                      <a href={tender.source_url} target="_blank" rel="noopener noreferrer" style={{ display: 'inline-flex', alignItems: 'center', gap: 4, fontSize: 12, fontWeight: 600, color: 'var(--color-blue)' }}>
                        Source listing <ExternalLink size={12} />
                      </a>
                    )}
                  </div>
                  <button onClick={() => handleImport(tender)} disabled={isImporting} style={{ display: 'inline-flex', alignItems: 'center', gap: 8, background: 'var(--color-blue)', color: '#ffffff', padding: '8px 16px', borderRadius: 'var(--radius-md)', fontSize: 13, fontWeight: 700, opacity: isImporting ? 0.7 : 1 }}>
                    {isImporting ? <><RefreshCw size={14} className="spin" /> Fetching documents…</> : <>Analyse this tender <ArrowRight size={14} /></>}
                  </button>
                </div>

                {isOpen && (
                  <div style={{ padding: '14px 20px', borderTop: '1px solid var(--color-border)' }}>
                    <p style={{ fontSize: 12, color: 'var(--color-text-secondary)', margin: '0 0 10px' }}>{q.basis}</p>
                    {q.turnover_check && (
                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 10 }}>
                        <CheckRow label="Average turnover (last 3 yrs)" passes={q.turnover_check.passes}
                          detail={`Yours ${formatInr(q.turnover_check.company_avg_inr)} vs needed ${formatInr(q.turnover_check.required_min_inr)}`} />
                        <CheckRow label={`Similar work${q.similar_work_check?.rule_triggered ? ` (${q.similar_work_check.rule_triggered})` : ''}`} passes={q.similar_work_check?.passes}
                          detail={`Best project ${formatInr(q.similar_work_check?.best_work_inr)} vs threshold ${formatInr(q.similar_work_check?.threshold_inr)}`} />
                        {q.emd_check && (
                          <CheckRow label="EMD exemption" passes={q.emd_check.exempt} detail={q.emd_check.basis} />
                        )}
                      </div>
                    )}
                  </div>
                )}
              </article>
            );
          })}
          {meta.hasMore && (
            <button onClick={() => load(meta.page + 1)} disabled={loadingMore} style={{ ...pill(false), alignSelf: 'center', fontWeight: 600, padding: '10px 20px' }}>
              {loadingMore ? 'Loading…' : 'Load more tenders'}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

export default TenderDiscovery;
