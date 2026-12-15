import { useEffect, useId, useState } from 'react';
import { Link } from 'react-router-dom';
import { Download, FileText, Mail, Check } from 'lucide-react';
import { Button, Notice } from '../../ui';
import api from '../../services/api';
import { useAuth } from '../../context/AuthContext';
import { WELCOME_COPY } from '../../lib/site';
import { clearGuestTender } from './guestTender';

const RESEND_SECONDS = 30;

/**
 * The download gate: the read is already on screen, the Word brief needs an account.
 * One email, one code, no page change: the tender moves into the new account and the file downloads.
 * Stages: offer -> email -> code -> done.
 */
export default function UnlockBrief({ tenderId, anonSessionId, title }) {
  const { isAuthenticated, verifyOtp, sendOtp, refreshUser } = useAuth();
  const emailId = useId();
  const codeId = useId();
  const [stage, setStage] = useState('offer');
  const [email, setEmail] = useState('');
  const [code, setCode] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const [wait, setWait] = useState(0);
  const [openId, setOpenId] = useState(tenderId);

  useEffect(() => {
    if (wait <= 0) return undefined;
    const t = setTimeout(() => setWait((w) => w - 1), 1000);
    return () => clearTimeout(t);
  }, [wait]);

  const filename = `BidBharo_brief_${(title || 'tender').replace(/[^A-Za-z0-9]+/g, '_').slice(0, 40)}.docx`;
  const canMigrate = Boolean(tenderId && anonSessionId);

  async function claimAndDownload() {
    let id = tenderId;
    if (canMigrate) {
      const mig = await api.migrateGuestSession(tenderId, anonSessionId);
      id = mig?.primary_tender_id || tenderId;
      clearGuestTender();
    }
    setOpenId(id);
    await api.downloadTenderBrief(id, filename);
    await refreshUser?.();
    setStage('done');
  }

  async function guarded(fn) {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (err) {
      setError({ message: err?.message || 'That didn’t work. Try again.', code: err?.code || null });
    } finally {
      setBusy(false);
    }
  }

  const start = () => (isAuthenticated ? guarded(claimAndDownload) : setStage('email'));

  const sendCode = (e) => {
    e?.preventDefault();
    return guarded(async () => {
      await sendOtp(email.trim());
      setCode('');
      setStage('code');
      setWait(RESEND_SECONDS);
    });
  };

  const verify = (e) => {
    e.preventDefault();
    return guarded(async () => {
      await verifyOtp(email.trim(), code.trim(), null, false, false);
      await claimAndDownload();
    });
  };

  if (stage === 'done') {
    return (
      <div className="unlock unlock-done" role="status">
        <Check aria-hidden="true" />
        <div className="stack-sm">
          <p className="strong">Your brief is downloading.</p>
          <p className="small muted">This tender is now in your account{isAuthenticated ? '' : `. ${WELCOME_COPY}`}</p>
          <div className="row">
            <Link to={`/tenders/${openId}/overview`} className="btn btn-primary btn-sm">Open this tender</Link>
            <Button size="sm" variant="ghost" onClick={() => guarded(() => api.downloadTenderBrief(openId, filename))}>Download again</Button>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="unlock">
      <div className="unlock-file">
        <FileText aria-hidden="true" />
        <div className="grow">
          <p className="strong">Tender brief</p>
          <p className="small muted">Word file · facts, requirements with page numbers, points to check</p>
        </div>
        {stage === 'offer' && (
          <Button variant="primary" onClick={start} disabled={busy}>
            <Download aria-hidden="true" /> Download brief
          </Button>
        )}
      </div>

      {stage === 'email' && (
        <form className="unlock-form stack-sm" onSubmit={sendCode}>
          <label htmlFor={emailId} className="strong small">Where should we send your sign-in code?</label>
          <div className="unlock-row">
            <input id={emailId} type="email" required autoFocus autoComplete="email" inputMode="email" className="input"
              placeholder="you@company.com" value={email} onChange={(e) => setEmail(e.target.value)} />
            <Button type="submit" variant="primary" disabled={busy || !email.trim()}>
              <Mail aria-hidden="true" /> Send code
            </Button>
          </div>
          <p className="xsmall muted">
            No password. {WELCOME_COPY}. By continuing you accept the <Link to="/terms">Terms</Link> and <Link to="/privacy">Privacy policy</Link>.
          </p>
          <p className="small">
            Prefer Google? <Link to={`/login?from=trial&download=1`}>Continue with Google</Link>
          </p>
        </form>
      )}

      {stage === 'code' && (
        <form className="unlock-form stack-sm" onSubmit={verify}>
          <label htmlFor={codeId} className="strong small">Enter the 6-digit code sent to {email}</label>
          <div className="unlock-row">
            <input id={codeId} required autoFocus autoComplete="one-time-code" inputMode="numeric" pattern="[0-9]{6}"
              maxLength={6} className="input unlock-code" placeholder="123456" value={code}
              onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))} />
            <Button type="submit" variant="primary" disabled={busy || code.length !== 6}>Verify and download</Button>
          </div>
          <p className="small">
            <button type="button" className="link-btn" onClick={() => { setStage('email'); setError(null); }}>Change email</button>
            {' · '}
            {wait > 0
              ? <span className="muted">Resend code in {wait}s</span>
              : <button type="button" className="link-btn" onClick={sendCode} disabled={busy}>Resend code</button>}
          </p>
        </form>
      )}

      {error && (
        <Notice tone="fail">
          <strong>{error.message}</strong>
          {error.code === 'email_unavailable' && <> <Link to="/login?from=trial&download=1">Continue with Google</Link>.</>}
        </Notice>
      )}
    </div>
  );
}
