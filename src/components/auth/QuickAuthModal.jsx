import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Button, Dialog, Field, Notice } from '../../ui';
import api from '../../services/api';
import { useAuth } from '../../context/AuthContext';
import { WELCOME_COPY } from '../../lib/site';

const GOOGLE_CLIENT_ID =
  import.meta.env.VITE_GOOGLE_CLIENT_ID || '726323238381-3l99pmukh4034pr50b5d17pnfj56157q.apps.googleusercontent.com';
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

function GoogleIcon(props) {
  return (
    <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true" {...props}>
      <path fill="#4285F4" d="M23.49 12.27c0-.79-.07-1.54-.19-2.27H12v4.51h6.47c-.29 1.48-1.14 2.73-2.4 3.58v3h3.86c2.26-2.09 3.56-5.17 3.56-8.82z" />
      <path fill="#34A853" d="M12 24c3.24 0 5.95-1.08 7.93-2.91l-3.86-3c-1.08.72-2.45 1.16-4.07 1.16-3.13 0-5.78-2.11-6.73-4.96H1.29v3.09C3.26 21.3 7.31 24 12 24z" />
      <path fill="#FBBC05" d="M5.27 14.29c-.25-.72-.38-1.49-.38-2.29s.14-1.57.38-2.29V6.62H1.29C.47 8.24 0 10.06 0 12s.47 3.76 1.29 5.38l3.98-3.09z" />
      <path fill="#EA4335" d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0 7.31 0 3.26 2.7 1.29 6.62l3.98 3.09c.95-2.85 3.6-4.96 6.73-4.96z" />
    </svg>
  );
}

/**
 * Reusable quick auth modal for public tender discovery (/explore & /explore/:irn).
 * Supports Google Sign-In/Sign-Up and Email + Password login or registration,
 * then hands control back to `onSuccess` so the user lands directly on the tender.
 */
export default function QuickAuthModal({
  open,
  onClose,
  onSuccess,
  nextPath = '/find',
  tenderTitle = '',
  defaultMode = 'login', // login | signup
}) {
  const { refreshUser } = useAuth();
  const [mode, setMode] = useState(defaultMode);
  const [company, setCompany] = useState('');
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [showPw, setShowPw] = useState(false);
  const [busy, setBusy] = useState(null); // google | form
  const [error, setError] = useState('');
  const latest = useRef({});

  const [prevOpen, setPrevOpen] = useState(open);
  if (prevOpen !== open) {
    setPrevOpen(open);
    if (open) {
      setMode(defaultMode);
      setError('');
      setBusy(null);
    }
  }

  async function complete(authCall) {
    await authCall();
    await refreshUser();
    onClose?.();
    onSuccess?.();
  }

  async function handleGoogleCredential(credential) {
    setBusy('google');
    setError('');
    try {
      const { mode: curMode, company: curCompany } = latest.current;
      await complete(() =>
        api.loginWithGoogle(credential, curMode === 'signup' ? curCompany.trim() || undefined : undefined, false, true)
      );
    } catch (err) {
      setError(err?.message || 'Google sign-in didn’t finish. Try email below.');
    } finally {
      setBusy(null);
    }
  }

  useEffect(() => {
    latest.current = { mode, company, handleGoogleCredential };
  });

  function startGoogle() {
    setError('');
    const g = window.google?.accounts;
    if (g?.oauth2) {
      setBusy('google');
      try {
        const client = g.oauth2.initTokenClient({
          client_id: GOOGLE_CLIENT_ID,
          scope: 'openid email profile',
          callback: (resp) => {
            if (resp?.error || !resp?.access_token) {
              setBusy(null);
              if (resp?.error && resp.error !== 'access_denied') {
                setError('Google sign-in didn’t finish. Try again or use email below.');
              }
              return;
            }
            latest.current.handleGoogleCredential(resp.access_token);
          },
          error_callback: (err) => {
            setBusy(null);
            if (err?.type !== 'popup_closed') {
              setError('Google popup was blocked. Allow pop-ups or use email below.');
            }
          },
        });
        client.requestAccessToken({ prompt: 'select_account' });
      } catch {
        setBusy(null);
        setError('Could not open Google sign-in. Use email below.');
      }
      return;
    }
    setError('Google sign-in is still loading. Wait a moment or continue with email below.');
  }

  async function handleSubmit(e) {
    e.preventDefault();
    setError('');
    const trimmedEmail = email.trim();
    if (!EMAIL_RE.test(trimmedEmail)) {
      setError('Enter a valid email address.');
      return;
    }
    if (mode === 'signup') {
      if (!company.trim()) {
        setError('Enter your company or firm name.');
        return;
      }
      if (password.length < 8) {
        setError('Password must be at least 8 characters.');
        return;
      }
    } else if (!password) {
      setError('Enter your password.');
      return;
    }

    setBusy('form');
    try {
      if (mode === 'signup') {
        await complete(() =>
          api.register(company.trim(), name.trim() || company.trim(), trimmedEmail, password, null, false, true)
        );
      } else {
        await complete(() => api.login(trimmedEmail, password));
      }
    } catch (err) {
      setError(err?.message || (mode === 'signup' ? 'Could not create account.' : 'Could not sign in.'));
    } finally {
      setBusy(null);
    }
  }

  const encodedNext = encodeURIComponent(nextPath);

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={mode === 'signup' ? 'Create free account to continue' : 'Sign in to read this tender'}
    >
      <div className="stack" style={{ gap: 'var(--s-4)' }}>
        {tenderTitle && (
          <p className="small muted" style={{ margin: 0 }}>
            Continue to <strong>{tenderTitle}</strong> to check eligibility, read the tender with AI, and download documents.
          </p>
        )}

        {error && <Notice tone="fail">{error}</Notice>}

        <Button
          type="button"
          variant="secondary"
          block
          loading={busy === 'google'}
          disabled={Boolean(busy)}
          onClick={startGoogle}
        >
          <GoogleIcon />
          <span>{mode === 'signup' ? 'Sign up with Google' : 'Continue with Google'}</span>
        </Button>

        <div className="auth-or" aria-hidden="true"><span>or with email and password</span></div>

        <div className="row" role="tablist" aria-label="Account option" style={{ gap: 6 }}>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'login'}
            className={`pub-blog-chip${mode === 'login' ? ' is-active' : ''}`}
            onClick={() => { setMode('login'); setError(''); }}
          >
            Sign in
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === 'signup'}
            className={`pub-blog-chip${mode === 'signup' ? ' is-active' : ''}`}
            onClick={() => { setMode('signup'); setError(''); }}
          >
            Create free account
          </button>
        </div>

        <form onSubmit={handleSubmit} className="stack" style={{ gap: 'var(--s-3)' }} noValidate>
          {mode === 'signup' && (
            <>
              <Field label="Company / firm name">
                {(p) => (
                  <input
                    {...p}
                    className="input"
                    type="text"
                    autoComplete="organization"
                    placeholder="e.g. Sharma Infra Pvt Ltd"
                    value={company}
                    onChange={(e) => setCompany(e.target.value)}
                    required
                  />
                )}
              </Field>
              <Field label="Your name (optional)">
                {(p) => (
                  <input
                    {...p}
                    className="input"
                    type="text"
                    autoComplete="name"
                    placeholder="e.g. Rajesh Sharma"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                  />
                )}
              </Field>
            </>
          )}

          <Field label="Email address">
            {(p) => (
              <input
                {...p}
                className="input"
                type="email"
                autoComplete="email"
                placeholder="you@company.com"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
              />
            )}
          </Field>

          <Field label="Password">
            {(p) => (
              <div className="row" style={{ gap: 6, width: '100%' }}>
                <input
                  {...p}
                  className="input grow"
                  type={showPw ? 'text' : 'password'}
                  autoComplete={mode === 'signup' ? 'new-password' : 'current-password'}
                  placeholder={mode === 'signup' ? 'At least 8 characters' : 'Your password'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  required
                />
                <button
                  type="button"
                  className="btn btn-ghost btn-sm"
                  onClick={() => setShowPw((s) => !s)}
                  aria-label={showPw ? 'Hide password' : 'Show password'}
                >
                  {showPw ? 'Hide' : 'Show'}
                </button>
              </div>
            )}
          </Field>

          <Button type="submit" variant="primary" block loading={busy === 'form'} disabled={Boolean(busy)}>
            {mode === 'signup' ? 'Create free account & continue' : 'Sign in & continue'}
          </Button>
        </form>

        <div className="row-between small muted" style={{ flexWrap: 'wrap', gap: 8 }}>
          <Link to={`/login?next=${encodedNext}`} onClick={onClose}>Use email sign-in code instead</Link>
          <span className="xsmall faint">
            By continuing, you agree to <Link to="/terms" onClick={onClose}>Terms</Link> &amp; <Link to="/privacy" onClick={onClose}>Privacy</Link>.
          </span>
        </div>

        {mode === 'signup' && (
          <p className="xsmall faint" style={{ margin: 0 }}>{WELCOME_COPY}.</p>
        )}
      </div>
    </Dialog>
  );
}
