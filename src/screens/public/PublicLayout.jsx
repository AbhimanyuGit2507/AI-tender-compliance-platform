import { useEffect, useId, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { Menu, X } from 'lucide-react';
import { Logo } from '../../app/AppShell';
import { useAuth } from '../../context/AuthContext';
import './public.css';
import { SITE } from '../../lib/site';

export const SUPPORT_EMAIL = SITE.supportEmail;
export const SUPPORT_HOURS = SITE.supportHours;

// Client-requested top nav (Home · Find tenders · Solutions · Pricing · Blog · Contact).
const NAV = [
  { to: '/', label: 'Home' },
  { to: '/explore', label: 'Find tenders' },
  { to: '/#how-it-works', label: 'Solutions', hash: true },
  { to: '/pricing', label: 'Pricing' },
  { to: '/blog', label: 'Blog' },
  { to: '/contact', label: 'Contact' },
];

function NavItem({ item, onClick }) {
  const { pathname, hash } = useLocation();
  const onHow = pathname === '/' && hash === '#how-it-works';
  const current = item.hash
    ? onHow
    : item.to === '/'
      ? pathname === '/' && !onHow
      : pathname === item.to || pathname.startsWith(`${item.to}/`);
  return (
    <Link to={item.to} className="pub-nav-link" aria-current={current ? 'page' : undefined} onClick={onClick}>
      {item.label}
    </Link>
  );
}

function Header({ variant }) {
  const { isAuthenticated } = useAuth();
  // The menu belongs to the location it was opened on, so any navigation closes it.
  const { key } = useLocation();
  const [openAt, setOpenAt] = useState(null);
  const open = openAt === key;
  const menuId = useId();
  const btnRef = useRef(null);
  const panelRef = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    panelRef.current?.querySelector('a')?.focus();
    const onKey = (e) => {
      if (e.key === 'Escape') {
        setOpenAt(null);
        btnRef.current?.focus();
      }
    };
    const onDoc = (e) => {
      if (!panelRef.current?.contains(e.target) && !btnRef.current?.contains(e.target)) setOpenAt(null);
    };
    document.addEventListener('keydown', onKey);
    document.addEventListener('mousedown', onDoc);
    return () => {
      document.removeEventListener('keydown', onKey);
      document.removeEventListener('mousedown', onDoc);
    };
  }, [open]);

  const close = () => setOpenAt(null);
  const minimal = variant === 'auth';

  const ctas = isAuthenticated ? (
    <Link to="/today" className="btn btn-primary">Go to Today</Link>
  ) : (
    <>
      <Link to="/login" className="btn btn-ghost pub-signin">Sign in</Link>
      <Link to="/try" className="btn btn-primary">Check a tender free</Link>
    </>
  );

  return (
    <header className="pub-header">
      <div className="pub-wrap pub-header-row">
        <Logo />
        {!minimal && (
          <>
            <nav className="pub-nav" aria-label="Main">
              {NAV.map((item) => <NavItem key={item.to} item={item} />)}
            </nav>
            <div className="pub-header-ctas">{ctas}</div>
            <button
              ref={btnRef}
              type="button"
              className="icon-btn pub-menu-btn"
              aria-expanded={open}
              aria-controls={menuId}
              aria-label={open ? 'Close menu' : 'Open menu'}
              onClick={() => setOpenAt(open ? null : key)}
            >
              {open ? <X aria-hidden="true" /> : <Menu aria-hidden="true" />}
            </button>
          </>
        )}
        {minimal && (
          <Link to="/" className="pub-back small">Back to home</Link>
        )}
      </div>
      {!minimal && (
        <div ref={panelRef} id={menuId} className="pub-menu" hidden={!open}>
          <nav aria-label="Main (mobile)" className="pub-menu-nav">
            {NAV.map((item) => <NavItem key={item.to} item={item} onClick={close} />)}
          </nav>
          <div className="pub-menu-ctas">{ctas}</div>
        </div>
      )}
    </header>
  );
}

function Footer({ note }) {
  return (
    <footer className="pub-footer">
      <div className="pub-wrap pub-footer-grid">
        <div className="stack-sm pub-footer-brand">
          <Logo />
          <p className="muted small">
            Tender eligibility checks and bid files for works contractors. Every result shows the page and clause it came from.
          </p>
        </div>
        <nav aria-label="Product" className="pub-footer-col">
          <h2>Product</h2>
          <Link to="/#how-it-works">How it works</Link>
          <Link to="/explore">Find tenders</Link>
          <Link to="/pricing">Pricing</Link>
          <Link to="/blog">Blog</Link>
          <Link to="/try">Check a tender free</Link>
          <Link to="/signup">Create free account</Link>
          <Link to="/login">Sign in</Link>
        </nav>
        <nav aria-label="Help and legal" className="pub-footer-col">
          <h2>Help and legal</h2>
          <Link to="/#faq">Questions and answers</Link>
          <Link to="/privacy">Privacy policy</Link>
          <Link to="/terms">Terms and conditions</Link>
          <Link to="/refunds">Refund policy</Link>
          <Link to="/contact">Contact</Link>
        </nav>
        <div className="pub-footer-col">
          <h2>Contact</h2>
          <a href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a>
          <span className="muted small">{SUPPORT_HOURS}</span>
        </div>
      </div>
      {note && <div className="pub-wrap"><p className="pub-footer-note xsmall">{note}</p></div>}
      <div className="pub-wrap pub-footer-base small faint">
        <span>© {new Date().getFullYear()} BidBharo</span>
        <span>BidBharo’s eligibility check is a preliminary assessment. The tendering authority’s decision is final.</span>
      </div>
    </footer>
  );
}

/** Header + main + footer for every public page. Scrolls to #hash targets after render. */
export default function PublicLayout({ children, variant, footerNote }) {
  const { pathname, hash } = useLocation();

  useEffect(() => {
    if (hash) {
      const el = document.getElementById(decodeURIComponent(hash.slice(1)));
      if (el) {
        el.scrollIntoView({ block: 'start' });
        return;
      }
    }
    window.scrollTo(0, 0);
  }, [pathname, hash]);

  return (
    <div className="pub" data-theme="light" style={{ colorScheme: 'light' }}>
      <a href="#main" className="skip-link">Skip to content</a>
      <Header variant={variant} />
      <main id="main" tabIndex={-1} className="pub-main">{children}</main>
      {variant === 'auth' ? (
        <footer className="pub-footer pub-footer-slim">
          <div className="pub-wrap pub-footer-base small faint">
            <span>© {new Date().getFullYear()} BidBharo</span>
            <span className="row">
              <Link to="/privacy">Privacy</Link>
              <Link to="/terms">Terms</Link>
              <a href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a>
            </span>
          </div>
        </footer>
      ) : (
        <Footer note={footerNote} />
      )}
    </div>
  );
}
