import React, { useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { ArrowRight, Menu, Moon, Sun, X } from 'lucide-react';
import { BidBharoLogo } from '../brand/BidKaroLogo';
import { useTheme } from '../../context/ThemeContext';
import { useAuth } from '../../context/AuthContext';

const TOP_NAV_LINKS = [
  { label: 'Home', to: '/' },
  { label: 'Solutions', to: '/solutions' },
  { label: 'Blog', to: '/blog' },
  { label: 'Contact Us', to: '/contact' },
];

const FOOTER_ESSENTIAL_LINKS = [
  { label: 'Contact Us', to: '/contact' },
  { label: 'FAQ', to: '/#faqs' },
  { label: 'Privacy Policy', to: '/privacy-policy' },
  { label: 'Terms and Conditions', to: '/terms-and-conditions' },
];

export function PublicHeader() {
  const navigate = useNavigate();
  const location = useLocation();
  const { isAuthenticated } = useAuth();
  const { resolvedTheme, setTheme } = useTheme();
  const isLight = resolvedTheme === 'light';
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  const isActive = (to) => {
    if (to === '/') return location.pathname === '/';
    return location.pathname === to || location.pathname.startsWith(`${to}/`);
  };

  const handleNavClick = (to) => {
    setMobileMenuOpen(false);
    if (to === '/solutions' && location.pathname === '/') {
      const el = document.getElementById('solutions');
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'start' });
        return;
      }
    }
    navigate(to);
  };

  return (
    <header
      style={{
        position: 'sticky',
        top: 0,
        zIndex: 50,
        width: '100%',
        background: isLight ? 'rgba(255, 255, 255, 0.92)' : 'rgba(6, 11, 24, 0.82)',
        backdropFilter: 'blur(20px)',
        WebkitBackdropFilter: 'blur(20px)',
        borderBottom: isLight ? '1px solid rgba(1, 37, 92, 0.09)' : '1px solid rgba(255, 255, 255, 0.08)',
        transition: 'background 150ms ease, border-color 150ms ease',
      }}
    >
      <div
        style={{
          maxWidth: 1240,
          margin: '0 auto',
          padding: '12px 24px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 16,
        }}
      >
        <Link
          to="/"
          style={{ display: 'flex', alignItems: 'center', flexShrink: 0, textDecoration: 'none' }}
          aria-label="BidBharo Home"
        >
          <BidBharoLogo variant="full" height={38} priority />
        </Link>

        {/* Primary Desktop Navigation */}
        <nav aria-label="Primary" className="hide-mobile">
          <ul
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 30,
              listStyle: 'none',
              margin: 0,
              padding: 0,
              fontSize: 14,
              fontFamily: 'var(--font-heading)',
              fontWeight: 600,
            }}
          >
            {TOP_NAV_LINKS.map((item) => {
              const active = isActive(item.to);
              return (
                <li key={item.to}>
                  <button
                    type="button"
                    onClick={() => handleNavClick(item.to)}
                    aria-current={active ? 'page' : undefined}
                    style={{
                      background: 'none',
                      border: 'none',
                      padding: '6px 2px',
                      cursor: 'pointer',
                      font: 'inherit',
                      color: active ? 'var(--accent-cta)' : 'var(--text-secondary)',
                      borderBottom: active ? '2px solid var(--accent-cta)' : '2px solid transparent',
                      transition: 'color 150ms ease, border-color 150ms ease',
                    }}
                  >
                    {item.label}
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>

        {/* Right Controls */}
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexShrink: 0 }}>
          <button
            type="button"
            onClick={() => setTheme(isLight ? 'dark' : 'light')}
            style={{
              background: 'transparent',
              border: isLight ? '1px solid #cbd5e1' : '1px solid rgba(255, 255, 255, 0.14)',
              borderRadius: 8,
              width: 36,
              height: 36,
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              cursor: 'pointer',
              color: isLight ? 'var(--accent-primary)' : '#f8fafc',
            }}
            title={isLight ? 'Switch to Dark Mode' : 'Switch to Light Mode'}
            aria-label={isLight ? 'Switch to Dark Mode' : 'Switch to Light Mode'}
          >
            {isLight ? <Moon size={16} /> : <Sun size={16} />}
          </button>

          {isAuthenticated ? (
            <button
              type="button"
              onClick={() => navigate('/workspace')}
              className="btn btn-primary"
              style={{ padding: '8px 18px', fontSize: 13 }}
            >
              <span>Open Workspace</span>
              <ArrowRight size={14} />
            </button>
          ) : (
            <button
              type="button"
              onClick={() => navigate('/login')}
              style={{
                padding: '8px 18px',
                fontSize: 13,
                fontWeight: 600,
                background: 'var(--accent-cta)',
                color: '#ffffff',
                border: 'none',
                borderRadius: 8,
                cursor: 'pointer',
                display: 'inline-flex',
                alignItems: 'center',
                gap: 6,
                boxShadow: '0 4px 14px rgba(236, 79, 1, 0.28)',
              }}
            >
              <span>Client Portal</span>
              <ArrowRight size={13} />
            </button>
          )}

          {/* Mobile Menu Toggle */}
          <button
            type="button"
            className="show-mobile-only"
            onClick={() => setMobileMenuOpen((prev) => !prev)}
            aria-expanded={mobileMenuOpen}
            aria-controls="public-mobile-nav"
            aria-label={mobileMenuOpen ? 'Close menu' : 'Open menu'}
            style={{
              background: 'transparent',
              border: isLight ? '1px solid #cbd5e1' : '1px solid rgba(255, 255, 255, 0.14)',
              borderRadius: 8,
              width: 36,
              height: 36,
              alignItems: 'center',
              justifyContent: 'center',
              cursor: 'pointer',
              color: 'var(--text-primary)',
            }}
          >
            {mobileMenuOpen ? <X size={18} /> : <Menu size={18} />}
          </button>
        </div>
      </div>

      {/* Mobile Navigation Panel */}
      {mobileMenuOpen && (
        <nav
          id="public-mobile-nav"
          aria-label="Mobile Primary"
          className="show-mobile-only"
          style={{
            flexDirection: 'column',
            gap: 4,
            padding: '10px 20px 18px',
            borderTop: '1px solid var(--border-subtle)',
            background: isLight ? '#ffffff' : 'rgba(6, 11, 24, 0.98)',
          }}
        >
          {TOP_NAV_LINKS.map((item) => {
            const active = isActive(item.to);
            return (
              <button
                key={item.to}
                type="button"
                onClick={() => handleNavClick(item.to)}
                aria-current={active ? 'page' : undefined}
                style={{
                  width: '100%',
                  textAlign: 'left',
                  padding: '10px 12px',
                  borderRadius: 8,
                  border: 'none',
                  cursor: 'pointer',
                  fontSize: 14,
                  fontWeight: 600,
                  background: active ? 'rgba(236, 79, 1, 0.10)' : 'transparent',
                  color: active ? 'var(--accent-cta)' : 'var(--text-primary)',
                }}
              >
                {item.label}
              </button>
            );
          })}
        </nav>
      )}
    </header>
  );
}

export function PublicFooter() {
  const navigate = useNavigate();
  const location = useLocation();
  const { resolvedTheme } = useTheme();
  const isLight = resolvedTheme === 'light';

  const handleFooterLink = (to) => {
    if (to === '/#faqs') {
      if (location.pathname === '/') {
        const el = document.getElementById('faqs');
        if (el) {
          el.scrollIntoView({ behavior: 'smooth', block: 'start' });
          return;
        }
      }
      navigate('/#faqs');
      return;
    }
    navigate(to);
  };

  return (
    <footer
      style={{
        borderTop: '1px solid var(--border-subtle)',
        padding: '54px 24px 32px',
        background: isLight ? '#f8fafc' : 'var(--bg-canvas)',
        fontSize: 13,
        color: 'var(--text-secondary)',
      }}
    >
      <div
        style={{
          maxWidth: 1140,
          margin: '0 auto',
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))',
          gap: 32,
          marginBottom: 40,
        }}
      >
        <div>
          <div style={{ display: 'flex', alignItems: 'center', marginBottom: 12 }}>
            <BidBharoLogo variant="full" height={34} />
          </div>
          <p style={{ fontSize: 12.5, lineHeight: 1.65, color: 'var(--text-muted)', marginBottom: 12 }}>
            From Tender Upload to Submission — BidBharo Helps You Prepare.
          </p>
          <p style={{ fontSize: 11.5, fontWeight: 700, letterSpacing: '0.02em', color: 'var(--accent-cta)' }}>
            Upload. Analyze. Check. Prepare. Review. Submit.
          </p>
        </div>

        <div>
          <div style={{ fontWeight: 700, color: 'var(--text-primary)', marginBottom: 12 }}>
            Explore
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 9, fontSize: 13 }}>
            <Link to="/" style={{ color: 'inherit', textDecoration: 'none' }}>Home</Link>
            <Link to="/solutions" style={{ color: 'inherit', textDecoration: 'none' }}>Solutions</Link>
            <Link to="/blog" style={{ color: 'inherit', textDecoration: 'none' }}>Blog</Link>
            <Link to="/try" style={{ color: 'inherit', textDecoration: 'none' }}>Guest Free Trial</Link>
          </div>
        </div>

        <div>
          <div style={{ fontWeight: 700, color: 'var(--text-primary)', marginBottom: 12 }}>
            Support &amp; Legal
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 9, fontSize: 13 }}>
            {FOOTER_ESSENTIAL_LINKS.map((item) => (
              <button
                key={item.to}
                type="button"
                onClick={() => handleFooterLink(item.to)}
                style={{
                  background: 'none',
                  border: 'none',
                  padding: 0,
                  textAlign: 'left',
                  font: 'inherit',
                  color: 'inherit',
                  cursor: 'pointer',
                }}
              >
                {item.label}
              </button>
            ))}
          </div>
        </div>

        <div>
          <div style={{ fontWeight: 700, color: 'var(--text-primary)', marginBottom: 12 }}>
            Portal Access
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 9, fontSize: 13 }}>
            <Link to="/login" style={{ color: 'inherit', textDecoration: 'none' }}>Sign In</Link>
            <Link to="/signup" style={{ color: 'inherit', textDecoration: 'none' }}>Register Organization</Link>
            <span style={{ color: 'var(--text-muted)', fontSize: 12 }}>
              CPWD · GeM · CPPP · NHAI · State Tenders
            </span>
          </div>
        </div>
      </div>

      <div
        style={{
          maxWidth: 1140,
          margin: '0 auto',
          paddingTop: 20,
          borderTop: '1px solid var(--border-subtle)',
          display: 'flex',
          justifyContent: 'space-between',
          alignItems: 'center',
          flexWrap: 'wrap',
          gap: 12,
          fontSize: 12,
          color: 'var(--text-muted)',
        }}
      >
        <div>© {new Date().getFullYear()} BidBharo. All rights reserved. AI Tender Documentation Platform.</div>
        <div>AI-assisted tender preparation; final eligibility is subject to the tendering authority.</div>
      </div>
    </footer>
  );
}

