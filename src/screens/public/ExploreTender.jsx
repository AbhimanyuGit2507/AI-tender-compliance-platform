import { useEffect, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Download, ExternalLink, FileSearch, FileText, Lock } from 'lucide-react';
import { Button, Countdown, ErrorState, Money, Notice, SkeletonList } from '../../ui';
import api from '../../services/api';
import { useAuth } from '../../context/AuthContext';
import { formatDateTime, formatINRShort, titleCaseSlug } from '../../lib/format';
import { useTitle } from '../../lib/useTitle';
import QuickAuthModal from '../../components/auth/QuickAuthModal';
import PublicLayout from './PublicLayout';
import '../screens.css';
import '../tender/tender.css';

const DATES = [
  ['published', 'Published'],
  ['prebid_meeting', 'Pre-bid meeting'],
  ['document_download_end', 'Documents close'],
  ['bid_submission_end', 'Bid submission closes'],
  ['bid_opening', 'Bid opening'],
];
const KINDS = { nit: 'Notice', bid_document: 'Bid document', boq: 'BOQ', corrigendum: 'Corrigendum', spec: 'Specification' };
const size = (bytes) => (!bytes ? null : bytes < 1048576 ? `${Math.ceil(bytes / 1024)} KB` : `${(bytes / 1048576).toFixed(1)} MB`);

export default function ExploreTender() {
  const { irn } = useParams();
  const navigate = useNavigate();
  const { isAuthenticated, isLoading: authLoading } = useAuth();
  const [t, setT] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [authOpen, setAuthOpen] = useState(false);

  useTitle(t ? t.title : 'Tender');

  // Signed-in users get the full eligibility + download view seamlessly.
  useEffect(() => {
    if (!authLoading && isAuthenticated && irn) {
      navigate(`/find/${encodeURIComponent(irn)}`, { replace: true });
    }
  }, [authLoading, isAuthenticated, irn, navigate]);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        setLoading(true);
        const res = await api.getPublicDiscoveryTender(irn);
        if (active) {
          setT(res);
          setError(null);
        }
      } catch (err) {
        if (active) setError(err);
      } finally {
        if (active) setLoading(false);
      }
    })();
    return () => { active = false; };
  }, [irn]);

  const targetPath = `/find/${encodeURIComponent(irn || '')}`;

  if (loading) {
    return (
      <PublicLayout>
        <div className="pub-wrap pub-page" aria-busy="true"><SkeletonList rows={4} h={96} /></div>
      </PublicLayout>
    );
  }

  if (error || !t) {
    const gone = error?.status === 404;
    return (
      <PublicLayout>
        <div className="pub-wrap pub-page">
          <ErrorState title={gone ? 'This tender is no longer listed.' : 'Could not load this tender.'} error={error} />
          <p className="center"><Link to="/explore">Back to Find live tenders</Link></p>
        </div>
      </PublicLayout>
    );
  }

  const sub = [(t.buyer?.chain || []).join(' / '), t.ref_no && `Ref. ${t.ref_no}`, t.source?.name].filter(Boolean).join(' · ');
  const dates = DATES.filter(([k]) => t.dates?.[k]);
  const extra = Object.entries(t.other_fields || {}).filter(([, v]) => v !== null && v !== '' && typeof v !== 'object');
  const where = [t.location?.district, titleCaseSlug(t.location?.state)].filter(Boolean).join(', ');
  const docs = t.documents || [];

  return (
    <PublicLayout>
      <div className="pub-wrap pub-page stack">
        <Link to="/explore" className="tp-back"><ArrowLeft aria-hidden="true" />Find live tenders</Link>

        <header className="stack-sm">
          <h1 className="tp-title">{t.title}</h1>
          {sub && <p className="tp-sub">{sub}</p>}
        </header>

        <dl className="facts">
          <div className="fact"><dt>Closes</dt><dd><Countdown at={t.dates?.bid_submission_end} /></dd></div>
          <div className="fact"><dt>Value</dt><dd><Money value={t.value_inr} fallback="Not published" /></dd></div>
          <div className="fact"><dt>EMD</dt><dd>{t.emd_inr ? formatINRShort(t.emd_inr) : <span className="faint">Not published</span>}</dd></div>
          <div className="fact"><dt>Tender fee</dt><dd>{t.fee_inr ? formatINRShort(t.fee_inr) : <span className="faint">Not published</span>}</dd></div>
          {where && <div className="fact"><dt>Place</dt><dd>{where}</dd></div>}
        </dl>

        {t.corrigenda?.length > 0 && (
          <Notice tone="info">
            This tender has been changed {t.corrigenda.length === 1 ? 'once' : `${t.corrigenda.length} times`}. Check the latest dates on the portal.
          </Notice>
        )}

        <section className="panel panel-pad stack-sm">
          <h2>Can you bid for this?</h2>
          <p className="muted">
            Sign in with Google or email to let BidBharo read every page, list eligibility rules, check your company documents, and download the tender files.
          </p>
          <div className="row" style={{ flexWrap: 'wrap', gap: 10 }}>
            <Button variant="primary" icon={FileSearch} onClick={() => setAuthOpen(true)}>
              Sign in to read tender
            </Button>
            <Button variant="secondary" icon={Download} onClick={() => setAuthOpen(true)}>
              Sign in to download documents
            </Button>
          </div>
        </section>

        <section className="panel" aria-label="Tender documents">
          <div className="panel-pad stack-sm">
            <div className="row-between">
              <h2>Documents ({docs.length})</h2>
              <span className="small muted" style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <Lock size={14} aria-hidden="true" /> Sign in required to download
              </span>
            </div>
            {docs.length === 0 ? (
              <p className="muted">The portal lists no documents for this tender.</p>
            ) : (
              <div className="row">
                <Button icon={Lock} onClick={() => setAuthOpen(true)}>Sign in to download all</Button>
              </div>
            )}
          </div>
          {docs.map((d) => (
            <div key={d.id || d.name} className="check-row">
              <FileText aria-hidden="true" className="inline-icon" />
              <div className="grow">
                <p className="small strong">{d.name}</p>
                <p className="xsmall faint">{[KINDS[d.kind] || 'Document', size(d.size_bytes)].filter(Boolean).join(' · ')}</p>
              </div>
              <Button size="sm" variant="ghost" icon={Lock} onClick={() => setAuthOpen(true)}>
                Sign in
              </Button>
            </div>
          ))}
        </section>

        {t.description && (
          <section className="panel panel-pad stack-sm">
            <h2>Description</h2>
            <p>{t.description}</p>
          </section>
        )}

        {(dates.length > 0 || extra.length > 0) && (
          <section className="panel panel-pad stack-sm">
            <h2>Dates and details</h2>
            <dl className="listing-details">
              {dates.map(([k, label]) => <div key={k}><dt>{label}</dt><dd>{formatDateTime(t.dates[k])}</dd></div>)}
              {extra.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{String(v)}</dd></div>)}
            </dl>
          </section>
        )}

        <p className="small faint">
          Listing from India Tenders Register. Confirm dates, fees and EMD on the tender portal before you bid.
          {t.url && <> <a href={t.url} target="_blank" rel="noreferrer">Open the source page <ExternalLink aria-hidden="true" className="inline-icon" /></a></>}
        </p>
      </div>

      <QuickAuthModal
        open={authOpen}
        onClose={() => setAuthOpen(false)}
        onSuccess={() => navigate(targetPath)}
        nextPath={targetPath}
        tenderTitle={t.title}
        defaultMode="login"
      />
    </PublicLayout>
  );
}

