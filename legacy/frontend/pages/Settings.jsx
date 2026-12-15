import React, { useState, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import {
  Zap,
  Check,
  ShieldCheck,
  Sparkles,
  ArrowRight,
  TrendingUp,
  Layers,
  History,
  Download,
  Sun,
  Moon,
  Monitor,
  CreditCard,
  Sliders,
  Building2,
  FileCheck2,
  Lock,
  Mail,
  Bell,
} from 'lucide-react';
import { useBidKaroStore } from '../context/BidKaroStoreContext';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import { PageHeader } from '../components/common/PageHeader';
import {
  startRazorpayCheckout,
  preloadRazorpaySDK,
  fetchNormalizedPacks,
  FALLBACK_PACKS,
} from '../services/razorpay';
import { PaymentSuccessModal } from '../components/modals/PaymentSuccessModal';
import api from '../services/api';

export function Settings() {
  const { credits, planTier, dailyFreeAvailable, purchaseCreditPack, ledgerHistory, invoices, companyVault } = useBidKaroStore();
  const { user } = useAuth();
  const themeContext = useTheme();
  const theme = themeContext?.theme || 'dark';
  const setTheme = themeContext?.setTheme || (() => {});
  const [purchaseNotice, setPurchaseNotice] = useState(null);
  const [activeTab, setActiveTab] = useState('billing'); // 'billing' | 'settings' | 'ledger'
  const [successPaymentResult, setSuccessPaymentResult] = useState(null);
  const [successModalOpen, setSuccessModalOpen] = useState(false);
  const [packs, setPacks] = useState(FALLBACK_PACKS);
  const [gatewayConfig, setGatewayConfig] = useState(null);

  // Brevo Email Notification Preferences
  const [emailPrefs, setEmailPrefs] = useState({
    marketing_opt_in: true,
    tender_alerts_opt_in: true,
    newsletter_opt_in: true,
  });
  const [emailPrefsSaving, setEmailPrefsSaving] = useState(false);
  const [emailPrefsNotice, setEmailPrefsNotice] = useState(null);

  useEffect(() => {
    preloadRazorpaySDK();
    let mounted = true;
    Promise.all([
      api.getEmailPreferences().catch(() => null),
      fetchNormalizedPacks(),
      api.getRazorpayConfig().catch(() => null),
    ]).then(([prefs, loadedPacks, cfg]) => {
      if (!mounted) return;
      if (prefs) {
        setEmailPrefs({
          marketing_opt_in: Boolean(prefs.marketing_opt_in),
          tender_alerts_opt_in: Boolean(prefs.tender_alerts_opt_in),
          newsletter_opt_in: Boolean(prefs.newsletter_opt_in),
        });
      }
      if (loadedPacks?.length) setPacks(loadedPacks);
      if (cfg) setGatewayConfig(cfg);
    });
    return () => {
      mounted = false;
    };
  }, []);

  const handleTogglePref = async (key) => {
    const updated = { ...emailPrefs, [key]: !emailPrefs[key] };
    setEmailPrefs(updated);
    setEmailPrefsSaving(true);
    setEmailPrefsNotice(null);

    try {
      await api.updateEmailPreferences(updated);
      setEmailPrefsNotice('Preferences saved & synchronized with Brevo.');
      setTimeout(() => setEmailPrefsNotice(null), 3500);
    } catch (err) {
      console.warn('Failed to update email preferences:', err);
    } finally {
      setEmailPrefsSaving(false);
    }
  };

  const PLAN_DETAILS = {
    single_pack: {
      name: 'Single Tender Pass',
      badge: '1 Full Tender',
      price: '₹199',
      features: ['1 Complete Tender Analysis', 'Full Compliance Matrix', 'BOQ Line Item Extraction', 'Standard Undertakings .DOCX'],
    },
    growth_pack: {
      name: '5 Tenders Growth Pack',
      badge: 'Active Subscription · Verified',
      price: '₹499',
      features: ['5 Complete Tender Analyses', 'Automated Technical Methodology Writer', 'Two-Layer Pre-Submission Audit', 'Priority Corrigendum Impact Tracking'],
    },
    pro_contractor: {
      name: 'Enterprise EPC 15-Tender Pack',
      badge: 'Enterprise Tier',
      price: '₹999',
      features: ['15 Complete Tender Analyses', 'Unlimited Pre-Bid Query Auto-Drafting', 'Multi-User Team Workspaces', 'Dedicated EPC Account Manager'],
    },
  };

  const activePlanInfo = PLAN_DETAILS[planTier] || PLAN_DETAILS.growth_pack;
  const [isProcessingPayment, setIsProcessingPayment] = useState(false);

  const handleBuy = async (pack) => {
    setIsProcessingPayment(true);
    await startRazorpayCheckout({
      planId: pack.id,
      planTitle: pack.title,
      priceInr: pack.priceInr,
      credits: pack.credits,
      user: user || {},
      companyVault: companyVault || {},
      onStart: () => setIsProcessingPayment(true),
      onSuccess: (res) => {
        setIsProcessingPayment(false);
        purchaseCreditPack(
          res.planTitle || pack.title,
          res.creditsAdded || pack.credits,
          res.amountInr || pack.priceInr,
          res
        );
        setSuccessPaymentResult({
          ...res,
          planTitle: res.planTitle || pack.title,
          amountInr: res.amountInr || pack.priceInr,
          creditsAdded: res.creditsAdded || pack.credits,
        });
        setSuccessModalOpen(true);
      },
      onError: (err) => {
        setIsProcessingPayment(false);
        setPurchaseNotice(`Notice: ${err}`);
        setTimeout(() => setPurchaseNotice(null), 4000);
      },
      onDismiss: () => {
        setIsProcessingPayment(false);
      },
    });
  };

  const TABS = [
    { id: 'billing', label: 'Subscription & Plans', icon: CreditCard, count: `${credits} Cr` },
    { id: 'settings', label: 'Workspace Settings', icon: Sliders },
    { id: 'ledger', label: 'Credit Ledger & Audit Trail', icon: History, count: ledgerHistory?.length ? `${ledgerHistory.length}` : null },
  ];

  return (
    <div className="animate-in" style={{ padding: '24px 28px 60px', maxWidth: 1200, margin: '0 auto' }}>
      {/* Standardized Page Header */}
      <PageHeader
        title="Plans, Credits & Workspace Settings"
        subtitle="Manage your tender credits, choose outcome-oriented procurement packs, and review credit ledger history."
        breadcrumbs={[
          { label: 'Workspace', to: '/workspace' },
          { label: 'Plans & Credits' },
        ]}
        actions={
          <div
            style={{
              display: 'flex',
              alignItems: 'center',
              gap: 8,
              padding: '6px 14px',
              borderRadius: 999,
              background: 'var(--accent-gradient)',
              color: '#FFFFFF',
              boxShadow: '0 2px 14px var(--accent-glow)',
            }}
          >
            <Zap size={14} fill="#FFFFFF" />
            <span style={{ fontSize: 13.5, fontWeight: 800, fontFamily: 'var(--font-mono)' }}>
              {credits} Available Credits
            </span>
          </div>
        }
      />

      {purchaseNotice && (
        <div
          className="glass-pod animate-in"
          style={{
            padding: '12px 18px',
            background: 'var(--status-pass-bg)',
            border: '1px solid var(--status-pass-border)',
            color: 'var(--status-pass-text)',
            fontWeight: 600,
            fontSize: 13,
            display: 'flex',
            alignItems: 'center',
            gap: 10,
            marginBottom: 20,
          }}
        >
          <Check size={16} /> {purchaseNotice}
        </div>
      )}

      {/* ── 3-TAB SEGMENTED NAVIGATION BAR (Master Blueprint Motion Pill) ── */}
      <div
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 8,
          borderBottom: '1px solid var(--border-subtle)',
          paddingBottom: 14,
          marginBottom: 24,
          overflowX: 'auto',
          position: 'relative',
        }}
      >
        {TABS.map((tab) => {
          const Icon = tab.icon;
          const isActive = activeTab === tab.id;

          return (
            <button
              key={tab.id}
              onClick={() => setActiveTab(tab.id)}
              style={{
                position: 'relative',
                display: 'flex',
                alignItems: 'center',
                gap: 8,
                padding: '9px 18px',
                borderRadius: 8,
                border: 'none',
                background: 'transparent',
                color: isActive ? '#FFFFFF' : 'var(--text-secondary)',
                fontSize: 13,
                fontWeight: isActive ? 700 : 500,
                cursor: 'pointer',
                transition: 'color 120ms ease',
                whiteSpace: 'nowrap',
                zIndex: 1,
              }}
            >
              {isActive && (
                <motion.div
                  layoutId="active-settings-pill"
                  transition={{ type: 'spring', stiffness: 380, damping: 30 }}
                  style={{
                    position: 'absolute',
                    inset: 0,
                    borderRadius: 8,
                    background: '#3B82F6',
                    boxShadow: '0 2px 12px rgba(59, 130, 246, 0.4)',
                    zIndex: -1,
                  }}
                />
              )}
              <Icon size={15} color={isActive ? '#FFFFFF' : 'var(--text-secondary)'} />
              <span>{tab.label}</span>
              {tab.count && (
                <span
                  style={{
                    fontSize: 11,
                    fontWeight: 700,
                    padding: '2px 7px',
                    borderRadius: 999,
                    background: isActive ? 'rgba(255, 255, 255, 0.22)' : 'var(--bg-elevated)',
                    color: isActive ? '#FFFFFF' : 'var(--text-muted)',
                  }}
                >
                  {tab.count}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* ── TAB 1: SUBSCRIPTION & BILLING ── */}
      {activeTab === 'billing' && (
        <div className="animate-in">
          {/* Active Subscription Status Card */}
          <div
            className="glass-pod"
            style={{
              padding: '20px 24px',
              marginBottom: 24,
              background: 'linear-gradient(135deg, rgba(16, 185, 129, 0.08) 0%, rgba(249, 115, 22, 0.05) 100%)',
              border: '1px solid rgba(16, 185, 129, 0.3)',
              boxShadow: '0 8px 30px rgba(0, 0, 0, 0.12)',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 14 }}>
              <div>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                  <span
                    style={{
                      fontSize: 11,
                      fontWeight: 800,
                      textTransform: 'uppercase',
                      letterSpacing: '0.05em',
                      color: '#10B981',
                      background: 'rgba(16, 185, 129, 0.15)',
                      padding: '2px 8px',
                      borderRadius: 6,
                    }}
                  >
                    {activePlanInfo.badge}
                  </span>
                  <span style={{ fontSize: 11.5, color: 'var(--text-tertiary)' }}>
                    90-Day Procurement Validity · Formal Purchase Registered
                  </span>
                </div>
                <div style={{ fontSize: 20, fontWeight: 800, color: 'var(--text-primary)', marginTop: 6, fontFamily: 'var(--font-heading)' }}>
                  Current Plan: {activePlanInfo.name}
                </div>
                <div style={{ fontSize: 12.5, color: 'var(--text-secondary)', marginTop: 4 }}>
                  Includes {activePlanInfo.features.join(' · ')}
                </div>
              </div>

              <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
                <div style={{ textAlign: 'right' }}>
                  <div style={{ fontSize: 11, color: 'var(--text-tertiary)', textTransform: 'uppercase', fontWeight: 600 }}>
                    Wallet Balance
                  </div>
                  <div style={{ fontSize: 22, fontWeight: 800, color: 'var(--accent-primary)', fontFamily: 'var(--font-mono)' }}>
                    {credits} Cr
                  </div>
                </div>
                <button
                  onClick={() => {
                    const el = document.getElementById('packs-section');
                    if (el) el.scrollIntoView({ behavior: 'smooth' });
                  }}
                  className="btn btn-primary"
                  style={{ padding: '8px 16px', fontSize: 12 }}
                >
                  Top Up / Upgrade
                </button>
              </div>
            </div>
          </div>

          {/* Modular Multi-Stage Pricing Diagram */}
          <div
            className="glass-pod"
            style={{
              padding: '20px 24px',
              marginBottom: 26,
              background: 'var(--bg-surface)',
            }}
          >
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 14 }}>
              <div>
                <div style={{ fontSize: 14, fontWeight: 700, color: 'var(--text-primary)' }}>
                  Modular Multi-Stage Pricing
                </div>
                <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 2 }}>
                  Pay only for the stages you run. Upgrading from Stage 1 to Stage 2 credits only the incremental difference.
                </div>
              </div>
              <span className="badge-status pass" style={{ fontSize: 11 }}>
                {dailyFreeAvailable ? '🟢 Daily Free Screening Ready' : 'Tiered Modular Billing'}
              </span>
            </div>

            {/* Visual 3-Node Connected Diagram (Responsive across mobile & desktop) */}
            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(190px, 1fr))', alignItems: 'stretch', gap: 12 }}>
              {/* Node 1 */}
              <div
                style={{
                  padding: 14,
                  borderRadius: 10,
                  background: 'var(--bg-elevated)',
                  border: '1px solid var(--border-subtle)',
                }}
              >
                <div style={{ fontSize: 10.5, fontWeight: 700, color: 'var(--accent-primary)', textTransform: 'uppercase' }}>
                  1 · Stage 1: NIT Screening
                </div>
                <div style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--text-primary)', marginTop: 2 }}>
                  15 Credits
                </div>
                <div style={{ fontSize: 11, color: 'var(--status-pass-text)', marginTop: 2 }}>
                  1st run every day is FREE
                </div>
              </div>

              {/* Node 2 */}
              <div
                style={{
                  padding: 14,
                  borderRadius: 10,
                  background: 'var(--bg-elevated)',
                  border: '1px solid var(--border-subtle)',
                }}
              >
                <div style={{ fontSize: 10.5, fontWeight: 700, color: 'var(--accent-primary)', textTransform: 'uppercase' }}>
                  2 · Stage 2: Eligibility Audit
                </div>
                <div style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--text-primary)', marginTop: 2 }}>
                  +25 Credits
                </div>
                <div style={{ fontSize: 11, color: 'var(--text-secondary)', marginTop: 2 }}>
                  Cumulative total: 40 Cr
                </div>
              </div>

              {/* Node 3 */}
              <div
                style={{
                  padding: 14,
                  borderRadius: 10,
                  background: 'var(--bg-elevated)',
                  border: '1px solid var(--accent-border)',
                }}
              >
                <div style={{ fontSize: 10.5, fontWeight: 700, color: 'var(--accent-primary)', textTransform: 'uppercase' }}>
                  3 · Stage 3: Bid Package Assembly
                </div>
                <div style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--text-primary)', marginTop: 2 }}>
                  +60 Credits
                </div>
                <div style={{ fontSize: 11, color: 'var(--text-secondary)', marginTop: 2 }}>
                  Final cumulative: 100 Cr
                </div>
              </div>
            </div>
          </div>

          {gatewayConfig && gatewayConfig.mode === 'unconfigured' && (
            <div
              className="glass-pod"
              style={{
                padding: '12px 18px',
                marginBottom: 18,
                background: 'rgba(245, 158, 11, 0.1)',
                border: '1px solid rgba(245, 158, 11, 0.35)',
                color: '#FBBF24',
                fontSize: 12.5,
                fontWeight: 600,
              }}
            >
              Razorpay live merchant credentials (`RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET`) are not set on the API server yet. Instant UPI & card checkout activates automatically once added in Render Environment.
            </div>
          )}

          {/* 3 Outcome-Oriented Procurement Packs */}
          <div id="packs-section" style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 16, marginBottom: 32 }}>
            {packs.map((pack) => {
              const isPop = pack.popular;

              return (
                <div
                  key={pack.id}
                  className="glass-pod"
                  style={{
                    padding: 22,
                    display: 'flex',
                    flexDirection: 'column',
                    justifyContent: 'space-between',
                    border: isPop ? '2px solid #3B82F6' : '1px solid var(--border-subtle)',
                    position: 'relative',
                    boxShadow: isPop ? '0 12px 40px -10px rgba(59, 130, 246, 0.4)' : 'var(--shadow-card)',
                  }}
                >
                  {isPop && (
                    <div
                      style={{
                        position: 'absolute',
                        top: -11,
                        right: 18,
                        background: '#3B82F6',
                        color: '#FFFFFF',
                        fontSize: 10.5,
                        fontWeight: 800,
                        padding: '2px 9px',
                        borderRadius: 999,
                        letterSpacing: '0.04em',
                        boxShadow: '0 2px 10px rgba(59, 130, 246, 0.45)',
                      }}
                    >
                      MOST POPULAR
                    </div>
                  )}

                  <div>
                    <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--accent-primary)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
                      {pack.badge}
                    </div>
                    <div style={{ fontSize: 17, fontWeight: 800, fontFamily: 'var(--font-heading)', color: 'var(--text-primary)', marginTop: 2 }}>
                      {pack.title}
                    </div>

                    <div style={{ display: 'flex', alignItems: 'baseline', gap: 6, margin: '14px 0 6px' }}>
                      <span style={{ fontSize: 32, fontWeight: 800, fontFamily: 'var(--font-display)', letterSpacing: '-0.03em', color: 'var(--text-primary)' }}>
                        ₹{pack.priceInr}
                      </span>
                      <span style={{ fontSize: 12, color: 'var(--text-tertiary)' }}>{pack.effective}</span>
                    </div>

                    <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--status-pass-text)', marginBottom: 16 }}>
                      ⚡ {pack.credits} Tender Credits Included
                    </div>

                    <div style={{ display: 'flex', flexDirection: 'column', gap: 8, borderTop: '1px solid var(--border-subtle)', paddingTop: 14 }}>
                      {pack.features.map((feat, fIdx) => (
                        <div key={fIdx} style={{ display: 'flex', alignItems: 'flex-start', gap: 8, fontSize: 12, lineHeight: 1.4 }}>
                          <Check size={13} color="var(--status-pass)" style={{ marginTop: 2, flexShrink: 0 }} />
                          <span style={{ color: 'var(--text-secondary)' }}>{feat}</span>
                        </div>
                      ))}
                    </div>
                  </div>

                  <button
                    disabled={isProcessingPayment}
                    onClick={() => handleBuy(pack)}
                    className={`btn ${isPop ? 'btn-primary' : 'btn-secondary'}`}
                    style={{ width: '100%', marginTop: 20, padding: '10px 0', fontSize: 13 }}
                  >
                    {isProcessingPayment ? 'Opening UPI / Razorpay...' : `Pay ₹${pack.priceInr} · ${pack.title}`}
                  </button>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* ── TAB 2: WORKSPACE SETTINGS & APPEARANCE ── */}
      {activeTab === 'settings' && (
        <div className="animate-in" style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
          {/* Visual Appearance / Theme Switcher */}
          <div
            className="glass-pod"
            style={{
              padding: '20px 24px',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'space-between',
              flexWrap: 'wrap',
              gap: 16,
            }}
          >
            <div>
              <div style={{ fontSize: 15, fontWeight: 800, color: 'var(--text-primary)', display: 'flex', alignItems: 'center', gap: 8 }}>
                <Sun size={17} color="var(--accent-primary)" />
                <span>Workspace Visual Appearance</span>
              </div>
              <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 4 }}>
                Switch between Obsidian Dark and Alabaster Light frosted glassmorphism across all workspaces.
              </div>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: 6, background: 'var(--bg-elevated)', padding: 4, borderRadius: 10, border: '1px solid var(--border-subtle)' }}>
              {[
                { id: 'dark', label: 'Obsidian Dark', icon: Moon },
                { id: 'light', label: 'Alabaster Light', icon: Sun },
                { id: 'auto', label: 'System Auto', icon: Monitor },
              ].map((mode) => {
                const Icon = mode.icon;
                const isActive = theme === mode.id;

                return (
                  <button
                    key={mode.id}
                    onClick={() => setTheme(mode.id)}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      gap: 6,
                      padding: '7px 16px',
                      borderRadius: 8,
                      border: 'none',
                      cursor: 'pointer',
                      fontSize: 12.5,
                      fontWeight: isActive ? 700 : 500,
                      background: isActive ? 'var(--accent-primary)' : 'transparent',
                      color: isActive ? '#FFFFFF' : 'var(--text-secondary)',
                      transition: 'all 140ms ease',
                    }}
                  >
                    <Icon size={14} />
                    <span>{mode.label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Organization & Statutory Profile Card */}
          <div className="glass-pod" style={{ padding: '22px 26px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10, marginBottom: 16 }}>
              <Building2 size={18} color="var(--accent-cta)" />
              <div>
                <div style={{ fontSize: 15, fontWeight: 800, color: 'var(--text-primary)' }}>
                  Organization Procurement Profile
                </div>
                <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 2 }}>
                  Baseline enterprise entity data synchronized across all NIT qualification checks and undertakings.
                </div>
              </div>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 14 }}>
              <div style={{ padding: 14, background: 'var(--bg-surface)', borderRadius: 8, border: '1px solid var(--border-subtle)' }}>
                <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase' }}>
                  Registered Entity Name
                </div>
                <div style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--text-primary)', marginTop: 4 }}>
                  {companyVault?.companyName || user?.company_name || 'Configure in Company Vault'}
                </div>
              </div>

              <div style={{ padding: 14, background: 'var(--bg-surface)', borderRadius: 8, border: '1px solid var(--border-subtle)' }}>
                <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase' }}>
                  Primary Business Category
                </div>
                <div style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--text-primary)', marginTop: 4 }}>
                  {companyVault?.businessType || 'General Civil Engineering & Construction'}
                </div>
              </div>

              <div style={{ padding: 14, background: 'var(--bg-surface)', borderRadius: 8, border: '1px solid var(--border-subtle)' }}>
                <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase' }}>
                  Operating Territory
                </div>
                <div style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--text-primary)', marginTop: 4 }}>
                  {companyVault?.location || 'Pan-India'}
                </div>
              </div>

              <div style={{ padding: 14, background: 'var(--bg-surface)', borderRadius: 8, border: '1px solid var(--border-subtle)' }}>
                <div style={{ fontSize: 11, fontWeight: 700, color: 'var(--text-muted)', textTransform: 'uppercase' }}>
                  Active Compliance Frameworks
                </div>
                <div style={{ fontSize: 12, fontWeight: 600, color: '#10b981', marginTop: 4 }}>
                  CPWD Works Manual · NHAI EPC · GeM GTC · Railways GFR 170
                </div>
              </div>
            </div>
          </div>

          {/* Brevo Email Delivery & Notification Opt-In Card */}
          <div className="glass-pod" style={{ padding: '22px 26px' }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 18, flexWrap: 'wrap', gap: 10 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                <Mail size={18} color="var(--accent-primary)" />
                <div>
                  <div style={{ fontSize: 15, fontWeight: 800, color: 'var(--text-primary)' }}>
                    Email Notifications & Tender Alerts (Brevo Network)
                  </div>
                  <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 2 }}>
                    Manage real-time tender intelligence alerts, weekly regulatory digests, and transaction notices.
                  </div>
                </div>
              </div>
              {emailPrefsNotice && (
                <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--status-pass-text)', background: 'var(--status-pass-bg)', padding: '4px 10px', borderRadius: 6, border: '1px solid var(--status-pass-border)' }}>
                  ✓ {emailPrefsNotice}
                </div>
              )}
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
              {/* Option 1: Live Tender Opportunity Alerts */}
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  padding: '14px 16px',
                  background: 'var(--bg-surface)',
                  borderRadius: 10,
                  border: '1px solid var(--border-subtle)',
                }}
              >
                <div>
                  <div style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--text-primary)' }}>
                    High-Value Tender Opportunity Alerts
                  </div>
                  <div style={{ fontSize: 11.5, color: 'var(--text-secondary)', marginTop: 2 }}>
                    Instant alerts for newly published CPWD, NHAI, Railways, and GeM tenders matching your vault criteria.
                  </div>
                </div>
                <button
                  type="button"
                  disabled={emailPrefsSaving}
                  onClick={() => handleTogglePref('tender_alerts_opt_in')}
                  style={{
                    padding: '6px 14px',
                    borderRadius: 20,
                    fontSize: 12,
                    fontWeight: 700,
                    cursor: 'pointer',
                    background: emailPrefs.tender_alerts_opt_in ? 'var(--status-pass-bg)' : 'var(--bg-elevated)',
                    color: emailPrefs.tender_alerts_opt_in ? 'var(--status-pass-text)' : 'var(--text-muted)',
                    border: emailPrefs.tender_alerts_opt_in ? '1px solid var(--status-pass-border)' : '1px solid var(--border-subtle)',
                    transition: 'all 0.15s ease',
                  }}
                >
                  {emailPrefs.tender_alerts_opt_in ? 'Subscribed ✓' : 'Disabled'}
                </button>
              </div>

              {/* Option 2: Weekly Procurement Digest */}
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  padding: '14px 16px',
                  background: 'var(--bg-surface)',
                  borderRadius: 10,
                  border: '1px solid var(--border-subtle)',
                }}
              >
                <div>
                  <div style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--text-primary)' }}>
                    Weekly Procurement Intelligence & Regulatory Brief
                  </div>
                  <div style={{ fontSize: 11.5, color: 'var(--text-secondary)', marginTop: 2 }}>
                    Weekly breakdown of GFR circulars, common disqualification clauses, and competitive margin trends.
                  </div>
                </div>
                <button
                  type="button"
                  disabled={emailPrefsSaving}
                  onClick={() => handleTogglePref('newsletter_opt_in')}
                  style={{
                    padding: '6px 14px',
                    borderRadius: 20,
                    fontSize: 12,
                    fontWeight: 700,
                    cursor: 'pointer',
                    background: emailPrefs.newsletter_opt_in ? 'var(--status-pass-bg)' : 'var(--bg-elevated)',
                    color: emailPrefs.newsletter_opt_in ? 'var(--status-pass-text)' : 'var(--text-muted)',
                    border: emailPrefs.newsletter_opt_in ? '1px solid var(--status-pass-border)' : '1px solid var(--border-subtle)',
                    transition: 'all 0.15s ease',
                  }}
                >
                  {emailPrefs.newsletter_opt_in ? 'Subscribed ✓' : 'Disabled'}
                </button>
              </div>

              {/* Option 3: Marketing & Master Opt-in */}
              <div
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  justifyContent: 'space-between',
                  padding: '14px 16px',
                  background: 'var(--bg-surface)',
                  borderRadius: 10,
                  border: '1px solid var(--border-subtle)',
                }}
              >
                <div>
                  <div style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--text-primary)' }}>
                    Platform Announcements & Webinar Invitations
                  </div>
                  <div style={{ fontSize: 11.5, color: 'var(--text-secondary)', marginTop: 2 }}>
                    Exclusive invites to pre-bid masterclasses and major BidBharo platform feature updates.
                  </div>
                </div>
                <button
                  type="button"
                  disabled={emailPrefsSaving}
                  onClick={() => handleTogglePref('marketing_opt_in')}
                  style={{
                    padding: '6px 14px',
                    borderRadius: 20,
                    fontSize: 12,
                    fontWeight: 700,
                    cursor: 'pointer',
                    background: emailPrefs.marketing_opt_in ? 'var(--status-pass-bg)' : 'var(--bg-elevated)',
                    color: emailPrefs.marketing_opt_in ? 'var(--status-pass-text)' : 'var(--text-muted)',
                    border: emailPrefs.marketing_opt_in ? '1px solid var(--status-pass-border)' : '1px solid var(--border-subtle)',
                    transition: 'all 0.15s ease',
                  }}
                >
                  {emailPrefs.marketing_opt_in ? 'Subscribed ✓' : 'Disabled'}
                </button>
              </div>
            </div>
          </div>

          {/* Data Privacy & Isolation Card */}
          <div className="glass-pod" style={{ padding: '20px 24px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 14 }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
              <div style={{ width: 38, height: 38, borderRadius: 8, background: 'rgba(16, 185, 129, 0.12)', border: '1px solid rgba(16, 185, 129, 0.3)', display: 'flex', alignItems: 'center', justifyContent: 'center' }}>
                <Lock size={18} color="#10b981" />
              </div>
              <div>
                <div style={{ fontSize: 14, fontWeight: 700, color: 'var(--text-primary)' }}>
                  Workspace Data Governance & Isolation
                </div>
                <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 2 }}>
                  Your tender documents, financial turnover audits, and pricing margins are strictly isolated to your tenant workspace.
                </div>
              </div>
            </div>
            <span className="badge-status pass" style={{ fontSize: 11 }}>
              ✓ Tenant Encrypted & Isolated
            </span>
          </div>
        </div>
      )}

      {/* ── TAB 3: CREDIT LEDGER & TAX INVOICES ── */}
      {activeTab === 'ledger' && (
        <div className="animate-in" style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
          {Array.isArray(invoices) && invoices.length > 0 && (
            <div className="glass-pod" style={{ padding: 22 }}>
              <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 14 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 14, fontWeight: 700, color: 'var(--text-primary)' }}>
                  <FileCheck2 size={16} color="var(--status-pass)" />
                  <span>GST Tax Invoices (SAC 998313)</span>
                </div>
                <span style={{ fontSize: 11.5, color: 'var(--text-tertiary)' }}>
                  18% GST Inclusive · Instant Receipt
                </span>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {invoices.map((inv) => (
                  <div
                    key={inv.invoice_no || inv.order_id}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      flexWrap: 'wrap',
                      gap: 10,
                      padding: '12px 16px',
                      background: 'var(--bg-surface)',
                      borderRadius: 8,
                      border: '1px solid var(--border-subtle)',
                      fontSize: 12.5,
                    }}
                  >
                    <div>
                      <div style={{ fontWeight: 700, color: 'var(--text-primary)' }}>
                        {inv.plan_name} · {inv.invoice_no || inv.order_id}
                      </div>
                      <div style={{ fontSize: 11, color: 'var(--text-tertiary)', marginTop: 2 }}>
                        {inv.paid_at ? new Date(inv.paid_at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : 'Verified'} · {inv.payment_method ? inv.payment_method.toUpperCase() : 'RAZORPAY'} · +{inv.credits_added} Cr
                      </div>
                    </div>
                    <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
                      <strong style={{ fontFamily: 'var(--font-mono)', fontSize: 13 }}>₹{inv.amount_inr}</strong>
                      {inv.invoice_no && (
                        <button
                          type="button"
                          className="btn btn-secondary"
                          style={{ padding: '5px 12px', fontSize: 11.5 }}
                          onClick={() => {
                            setSuccessPaymentResult({
                              invoiceNo: inv.invoice_no,
                              paymentId: inv.payment_id,
                              orderId: inv.order_id,
                              planTitle: inv.plan_name,
                              amountInr: inv.amount_inr,
                              creditsAdded: inv.credits_added,
                              newBalance: credits,
                            });
                            setSuccessModalOpen(true);
                          }}
                        >
                          <Download size={12} /> View Invoice
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div className="glass-pod" style={{ padding: 22 }}>
            <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 16 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 14, fontWeight: 700, color: 'var(--text-primary)' }}>
                <History size={16} color="var(--accent-primary)" />
                <span>Workspace Credit Ledger & Audit Trail</span>
              </div>
              <span style={{ fontSize: 12, color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)' }}>
                Real-time balance: <strong style={{ color: 'var(--accent-cta)' }}>{credits} Cr</strong>
              </span>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {ledgerHistory && ledgerHistory.length > 0 ? (
                ledgerHistory.map((tx) => (
                  <div
                    key={tx.id}
                    style={{
                      display: 'flex',
                      alignItems: 'center',
                      justifyContent: 'space-between',
                      padding: '12px 16px',
                      background: 'var(--bg-surface)',
                      borderRadius: 8,
                      border: '1px solid var(--border-subtle)',
                      fontSize: 12.5,
                    }}
                  >
                    <div>
                      <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{tx.desc}</div>
                      <div style={{ fontSize: 11, color: 'var(--text-tertiary)', marginTop: 2 }}>{tx.date}</div>
                    </div>

                    <div style={{ textAlign: 'right' }}>
                      <span
                        style={{
                          fontWeight: 700,
                          fontFamily: 'var(--font-mono)',
                          fontSize: 13,
                          color: tx.delta?.startsWith('+') ? 'var(--status-pass-text)' : 'var(--text-primary)',
                        }}
                      >
                        {tx.delta}
                      </span>
                      <div style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>
                        {tx.costInr ? `₹${tx.costInr}` : `Balance: ${tx.balance} Cr`}
                      </div>
                    </div>
                  </div>
                ))
              ) : (
                <div style={{ padding: '24px', textAlign: 'center', color: 'var(--text-secondary)', fontSize: 13 }}>
                  No transaction history recorded yet.
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Verified Razorpay Payment Success & GST Invoice Modal */}
      <PaymentSuccessModal
        isOpen={successModalOpen}
        onClose={() => setSuccessModalOpen(false)}
        paymentResult={successPaymentResult}
      />
    </div>
  );
}

export default Settings;
