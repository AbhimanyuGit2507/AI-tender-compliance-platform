import { useEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import { Button, Field, Notice } from '../../ui';
import api from '../../services/api';
import { useAuth } from '../../context/AuthContext';
import { useTitle } from '../../lib/useTitle';
import { WELCOME_COPY } from '../../lib/site';
import PublicLayout from './PublicLayout';
import { clearGuestTender, readGuestTender } from './guestTender';

const GOOGLE_CLIENT_ID =
  import.meta.env.VITE_GOOGLE_CLIENT_ID || '726323238381-3l99pmukh4034pr50b5d17pnfj56157q.apps.googleusercontent.com';
const RESEND_SECONDS = 30;
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;

/** Only same-site paths: blocks open redirects like //evil.com. */
function safeNext(v) {
  return v && v.startsWith('/') && !v.startsWith('//') && !v.startsWith('/\\') ? v : null;
}

function GoogleIcon(props) {
  return (
    <svg viewBox="0 0 24 24" fill="currentColor" {...props}>
      <path d="M21.35 11.1H12v2.98h5.35c-.23 1.4-1.66 4.1-5.35 4.1-3.22 0-5.85-2.67-5.85-5.96S8.78 6.26 12 6.26c1.83 0 3.06.78 3.76 1.45l2.57-2.47C16.68 3.7 14.55 2.75 12 2.75 6.9 2.75 2.75 6.9 2.75 12S6.9 21.25 12 21.25c5.34 0 8.88-3.75 8.88-9.04 0-.61-.07-1.07-.15-1.53z" />
    </svg>
  );
}

export default function SignIn({ mode = 'login' }) {
  const signup = mode === 'signup';
  useTitle(signup ? 'Create account' : 'Sign in');
  const navigate = useNavigate();
  const location = useLocation();
  const [params] = useSearchParams();
  const { refreshUser } = useAuth();

  const [method, setMethod] = useState(location.state?.method || 'code'); // code | password | forgot
  const [step, setStep] = useState('email'); // code: email → code · forgot: email → reset
  const [email, setEmail] = useState(location.state?.email || '');
  const [company, setCompany] = useState('');
  const [code, setCode] = useState('');
  const [password, setPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [showPw, setShowPw] = useState(false);
  const [optIn, setOptIn] = useState(false); // marketing: product updates and tips, off by default
  const [alertsOptIn, setAlertsOptIn] = useState(true); // service email: alerts the user sets up, on by default
  const [busy, setBusy] = useState(null); // google | form | resend
  const [error, setError] = useState(null);
  const [fieldErr, setFieldErr] = useState({});
  const [info, setInfo] = useState('');
  const [devCode, setDevCode] = useState('');
  const [resendIn, setResendIn] = useState(0);
  const [guest] = useState(readGuestTender);

  // Google callbacks outlive renders; they read current values through this ref (no stale company / consent).
  const latest = useRef({});

  // /login ↔ /signup can reuse this instance: reset the flow when the mode changes.
  const [prevMode, setPrevMode] = useState(mode);
  if (prevMode !== mode) {
    setPrevMode(mode);
    setError(null);
    setFieldErr({});
    setInfo('');
    setStep('email');
    setCode('');
  }

  useEffect(() => {
    if (resendIn <= 0) return undefined;
    const t = setTimeout(() => setResendIn((s) => s - 1), 1000);
    return () => clearTimeout(t);
  }, [resendIn]);

  useEffect(() => { api.wakeServer(); }, []);

  // One Tap / ID-token flow, initialised once.
  useEffect(() => {
    let tries = 0;
    const init = () => {
      if (!window.google?.accounts?.id) return false;
      try {
        window.google.accounts.id.initialize({
          client_id: GOOGLE_CLIENT_ID,
          callback: (r) => r?.credential && latest.current.onGoogle?.(r.credential),
          auto_select: false,
        });
      } catch {
        /* Google script blocked or misconfigured: the button reports it */
      }
      return true;
    };
    if (init()) return undefined;
    const timer = setInterval(() => {
      tries += 1;
      if (init() || tries > 40) clearInterval(timer);
    }, 300);
    return () => clearInterval(timer);
  }, []);

  /** Sign in, carry the trial tender over, then leave. Migration is awaited before navigating. */
  async function finish(authCall) {
    await authCall(); // stores the token; user state is set below so RequireGuest can't redirect early
    let dest = safeNext(params.get('next'));
    const g = readGuestTender();
    if (g?.id && g.anonSessionId) {
      try {
        const mig = await api.migrateGuestSession(g.id, g.anonSessionId);
        if (!dest) dest = `/tenders/${mig?.primary_tender_id || g.id}/overview`;
        if (params.get('download') === '1') {
          try { await api.downloadTenderBrief(mig?.primary_tender_id || g.id); } catch { /* the brief is also on the tender */ }
        }
        clearGuestTender();
      } catch (err) {
        // Gone or already someone's: forget it. Anything else is tried again at the next sign-in.
        if ([404, 409, 410].includes(err?.status)) clearGuestTender();
      }
    }
    await refreshUser();
    navigate(dest || '/today', { replace: true });
  }

  async function attempt(kind, fn) {
    setBusy(kind);
    setError(null);
    setInfo('');
    try {
      await fn();
    } catch (err) {
      setError({
        message: err?.message || 'That didn’t work. Try again.',
        code: err?.code || null,
        suggested: err?.suggestedMethod || null,
      });
    } finally {
      setBusy(null);
    }
  }

  function onGoogle(credential) {
    const { company: c, optIn: o, alertsOptIn: a, signup: s } = latest.current;
    attempt('google', () => finish(() => api.loginWithGoogle(credential, s ? c.trim() || undefined : undefined, Boolean(o), Boolean(a))));
  }

  useEffect(() => {
    latest.current = { company, optIn, alertsOptIn, signup, onGoogle };
  });

  function startGoogle() {
    setError(null);
    setInfo('');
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
                setError({ message: 'Google sign-in didn’t finish. Try again, or use your email below.' });
              }
              return;
            }
            latest.current.onGoogle(resp.access_token);
          },
          error_callback: (err) => {
            setBusy(null);
            if (err?.type !== 'popup_closed') {
              setError({ message: 'The Google window was blocked. Allow pop-ups for this site, or use your email below.' });
            }
          },
        });
        client.requestAccessToken({ prompt: 'select_account' });
      } catch {
        setBusy(null);
        setError({ message: 'The Google window didn’t open. Allow pop-ups for this site, or use your email below.' });
      }
      return;
    }
    if (g?.id) {
      setBusy('google');
      g.id.prompt((n) => {
        if (n?.isNotDisplayed?.() || n?.isSkippedMoment?.()) {
          setBusy(null);
          setError({ message: 'Google sign-in isn’t available in this browser right now. Use your email below.' });
        }
      });
      return;
    }
    setError({ message: 'Google sign-in is blocked in this browser, often by an ad blocker. Use your email below.' });
  }

  function validate({ needCompany, needPassword } = {}) {
    const fe = {};
    if (needCompany && company.trim().length < 2) fe.company = 'Enter your company or firm name.';
    if (!EMAIL_RE.test(email.trim())) fe.email = 'Enter a valid email address, like name@firm.com.';
    if (needPassword === 'new' && password.length < 8) fe.password = 'Use at least 8 characters.';
    if (needPassword === 'any' && !password) fe.password = 'Enter your password.';
    setFieldErr(fe);
    return Object.keys(fe).length === 0;
  }

  async function sendCode(isResend) {
    const res = await api.sendOtp(email.trim());
    setStep('code');
    setResendIn(RESEND_SECONDS);
    setDevCode(res?.dev_otp || '');
    setInfo(`${isResend ? 'New code sent' : 'We sent a 6-digit code'} to ${email.trim()}. It can take a minute to arrive. Check spam too.`);
  }

  function onSendCode(e) {
    e.preventDefault();
    if (!validate({ needCompany: signup })) return;
    attempt('form', () => sendCode(false));
  }

  function onVerify(e) {
    e.preventDefault();
    if (!/^\d{6}$/.test(code)) {
      setFieldErr({ code: 'Enter the 6 digits from the email.' });
      return;
    }
    setFieldErr({});
    attempt('form', () => finish(() => api.verifyOtp(email.trim(), code, signup ? company.trim() : undefined, optIn, alertsOptIn)));
  }

  function onPassword(e) {
    e.preventDefault();
    if (!validate({ needCompany: signup, needPassword: signup ? 'new' : 'any' })) return;
    attempt('form', () => finish(() => (signup
      ? api.register(company.trim(), null, email.trim(), password, null, optIn, alertsOptIn)
      : api.login(email.trim(), password))));
  }

  function onForgot(e) {
    e.preventDefault();
    if (step === 'email') {
      if (!validate()) return;
      attempt('form', async () => {
        await api.forgotPassword(email.trim());
        setStep('reset');
        setCode('');
        setInfo(`If ${email.trim()} has an account, we sent a 6-digit reset code to it.`);
      });
      return;
    }
    const fe = {};
    if (!/^\d{6}$/.test(code)) fe.code = 'Enter the 6 digits from the email.';
    if (newPassword.length < 8) fe.newPassword = 'Use at least 8 characters.';
    setFieldErr(fe);
    if (Object.keys(fe).length) return;
    attempt('form', async () => {
      await api.resetPassword(email.trim(), code, newPassword);
      setMethod('password');
      setStep('email');
      setPassword(newPassword);
      setCode('');
      setInfo('Password changed. Sign in with your new password.');
    });
  }

  function switchMethod(m) {
    setMethod(m);
    setStep('email');
    setCode('');
    setError(null);
    setFieldErr({});
    setInfo('');
  }

  function goLogin(m) {
    switchMethod(m);
    if (signup) navigate(`/login${location.search}`, { state: { method: m, email } });
  }

  const modeSwitch = signup
    ? <>Already have an account? <Link to={`/login${location.search}`} state={{ email }}>Sign in</Link></>
    : <>New to BidBharo? <Link to={`/signup${location.search}`} state={{ email }}>Create free account</Link></>;

  const companyField = signup && (
    <Field label="Company name" hint="As on your GST or contractor registration. You can change it later." error={fieldErr.company}>
      {(p) => <input {...p} className="input" autoComplete="organization" value={company} onChange={(e) => setCompany(e.target.value)} />}
    </Field>
  );

  const emailField = (
    <Field label="Email" error={fieldErr.email}>
      {(p) => (
        <input
          {...p}
          className="input"
          type="email"
          inputMode="email"
          autoComplete="email"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
        />
      )}
    </Field>
  );

  // Two separate choices: alerts the user sets up are a service (on), marketing is opt-in (off).
  const consent = signup && (
    <div className="stack-sm">
      <label className="check auth-consent">
        <input type="checkbox" checked={alertsOptIn} onChange={(e) => setAlertsOptIn(e.target.checked)} />
        <span>Email me tender alerts I set up (saved-search digest, deadlines)</span>
      </label>
      <label className="check auth-consent">
        <input type="checkbox" checked={optIn} onChange={(e) => setOptIn(e.target.checked)} />
        <span>Product updates and tips</span>
      </label>
    </div>
  );
  const emailDown = error?.code === 'email_unavailable';

  const submitLabel = signup ? 'Create account' : 'Sign in';

  return (
    <PublicLayout variant="auth">
      <div className="auth">
        <div className="stack-sm">
          <h1>{signup ? 'Create your free account' : 'Sign in to BidBharo'}</h1>
          <p className="muted">
            {signup
              ? `Check tenders against your company papers. No card needed. ${WELCOME_COPY}.`
              : 'Welcome back. Use the same method you signed up with.'}
          </p>
        </div>

        {params.get('expired') && <Notice tone="warn">Your session ended. Sign in again.</Notice>}
        {guest?.id && (
          <Notice>
            Your trial tender{guest.title ? <> “<strong>{guest.title}</strong>”</> : null} will be added to your account.
          </Notice>
        )}

        <Button block size="lg" variant={emailDown ? 'primary' : 'secondary'} icon={GoogleIcon} loading={busy === 'google'} onClick={startGoogle}>
          Continue with Google
        </Button>

        <div className="auth-or" role="separator"><span>or use your email</span></div>

        <div aria-live="polite">{info && <Notice tone="pass">{info}</Notice>}</div>

        {error && (
          <AuthError
            error={error}
            email={email}
            search={location.search}
            onGoogle={startGoogle}
            onMethod={goLogin}
          />
        )}

        {method === 'code' && step === 'email' && (
          <form className="stack" onSubmit={onSendCode} noValidate>
            {companyField}
            {emailField}
            {consent}
            <Button type="submit" variant="primary" size="lg" block loading={busy === 'form'}>Send code</Button>
            <button type="button" className="link-btn" onClick={() => switchMethod('password')}>Use password instead</button>
          </form>
        )}

        {method === 'code' && step === 'code' && (
          <form className="stack" onSubmit={onVerify} noValidate>
            <p className="small">
              Code sent to <strong>{email.trim()}</strong>.{' '}
              <button type="button" className="link-btn" onClick={() => switchMethod('code')}>Change email</button>
            </p>
            <Field label="6-digit code" error={fieldErr.code}>
              {(p) => (
                <input
                  {...p}
                  className="input auth-code"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  pattern="[0-9]*"
                  maxLength={6}
                  autoFocus
                  value={code}
                  onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                />
              )}
            </Field>
            {devCode && <p className="xsmall faint">Development code: {devCode}</p>}
            <Button type="submit" variant="primary" size="lg" block loading={busy === 'form'}>{submitLabel}</Button>
            <p className="small muted">
              {resendIn > 0 ? (
                <>Didn’t get it? You can resend in {resendIn} s.</>
              ) : (
                <button
                  type="button"
                  className="link-btn"
                  disabled={busy === 'resend'}
                  onClick={() => attempt('resend', () => sendCode(true))}
                >
                  Resend code
                </button>
              )}
            </p>
          </form>
        )}

        {method === 'password' && (
          <form className="stack" onSubmit={onPassword} noValidate>
            {companyField}
            {emailField}
            <Field label="Password" hint={signup ? 'At least 8 characters.' : undefined} error={fieldErr.password}>
              {(p) => (
                <input
                  {...p}
                  className="input"
                  type={showPw ? 'text' : 'password'}
                  autoComplete={signup ? 'new-password' : 'current-password'}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                />
              )}
            </Field>
            <div className="row-between">
              <button type="button" className="link-btn" aria-pressed={showPw} onClick={() => setShowPw((s) => !s)}>
                {showPw ? 'Hide password' : 'Show password'}
              </button>
              {!signup && (
                <button type="button" className="link-btn" onClick={() => switchMethod('forgot')}>Forgot password?</button>
              )}
            </div>
            {consent}
            <Button type="submit" variant="primary" size="lg" block loading={busy === 'form'}>{submitLabel}</Button>
            <button type="button" className="link-btn" onClick={() => switchMethod('code')}>Use email code instead</button>
          </form>
        )}

        {method === 'forgot' && (
          <form className="stack" onSubmit={onForgot} noValidate>
            <div className="stack-sm">
              <h2 className="auth-h2">Reset your password</h2>
              <p className="small muted">We’ll email you a 6-digit code to set a new password.</p>
            </div>
            {step === 'email' ? (
              emailField
            ) : (
              <>
                <Field label="6-digit reset code" error={fieldErr.code}>
                  {(p) => (
                    <input
                      {...p}
                      className="input auth-code"
                      inputMode="numeric"
                      autoComplete="one-time-code"
                      pattern="[0-9]*"
                      maxLength={6}
                      value={code}
                      onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                    />
                  )}
                </Field>
                <Field label="New password" hint="At least 8 characters." error={fieldErr.newPassword}>
                  {(p) => (
                    <input
                      {...p}
                      className="input"
                      type="password"
                      autoComplete="new-password"
                      value={newPassword}
                      onChange={(e) => setNewPassword(e.target.value)}
                    />
                  )}
                </Field>
              </>
            )}
            <Button type="submit" variant="primary" size="lg" block loading={busy === 'form'}>
              {step === 'email' ? 'Send reset code' : 'Set new password'}
            </Button>
            <button type="button" className="link-btn" onClick={() => switchMethod('password')}>Back to sign in</button>
          </form>
        )}

        <div className="stack-sm auth-foot small">
          <p>{modeSwitch}</p>
          <p className="muted">
            By continuing, you agree to the <Link to="/terms" target="_blank" rel="noopener">Terms</Link> and{' '}
            <Link to="/privacy" target="_blank" rel="noopener">Privacy policy</Link>.
          </p>
        </div>
      </div>
    </PublicLayout>
  );
}

function AuthError({ error, email, search, onGoogle, onMethod }) {
  const who = email.trim() ? <strong>{email.trim()}</strong> : 'this email';
  switch (error.code) {
    case 'email_unavailable':
      return (
        <Notice tone="warn">
          <p>We can’t send email codes right now. Continue with Google or use your password.</p>
          <div className="row auth-actions">
            <Button size="sm" onClick={() => onMethod('password')}>Use your password</Button>
          </div>
        </Notice>
      );
    case 'ACCOUNT_EXISTS':
      return (
        <Notice tone="warn">
          <p>An account for {who} already exists. Sign in instead.</p>
          <div className="row auth-actions">
            {error.suggested === 'google' ? (
              <Button size="sm" variant="primary" onClick={onGoogle}>Continue with Google</Button>
            ) : (
              <Button size="sm" variant="primary" onClick={() => onMethod('password')}>Sign in with password</Button>
            )}
            <Button size="sm" onClick={() => onMethod('code')}>Email me a code</Button>
          </div>
        </Notice>
      );
    case 'ACCOUNT_USES_GOOGLE':
      return (
        <Notice tone="warn">
          <p>This account signs in with Google. It doesn’t have a password.</p>
          <div className="row auth-actions">
            <Button size="sm" variant="primary" onClick={onGoogle}>Continue with Google</Button>
          </div>
        </Notice>
      );
    case 'ACCOUNT_USES_OTP':
      return (
        <Notice tone="warn">
          <p>This account signs in with a code sent to your email, not a password.</p>
          <div className="row auth-actions">
            <Button size="sm" variant="primary" onClick={() => onMethod('code')}>Email me a code</Button>
          </div>
        </Notice>
      );
    case 'ERR_NO_ACCOUNT':
      return (
        <Notice tone="warn">
          <p>There’s no account for {who}.</p>
          <div className="row auth-actions">
            <Link to={`/signup${search}`} state={{ email }} className="btn btn-primary btn-sm">Create free account</Link>
          </div>
        </Notice>
      );
    default:
      return <Notice tone="fail">{error.message}</Notice>;
  }
}
