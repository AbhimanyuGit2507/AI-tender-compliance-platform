import React, { useState, useEffect, useCallback, useRef } from 'react';
import { Link } from 'react-router-dom';
import {
  LayoutDashboard,
  Users,
  CreditCard,
  Terminal,
  Shield,
  RefreshCw,
  AlertCircle,
  CheckCircle2,
  Lock,
  BookOpen,
  Activity,
  BarChart3,
  MessageSquare,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { PageHeader } from '../components/common/PageHeader';
import api from '../services/api';

import { AdminOverviewTab } from '../components/admin/AdminOverviewTab';
import { AdminCustomersTab } from '../components/admin/AdminCustomersTab';
import { AdminPlansTab } from '../components/admin/AdminPlansTab';
import { AdminLogsTab } from '../components/admin/AdminLogsTab';
import { AdminBlogsTab } from '../components/admin/AdminBlogsTab';
import { AdminOpsTab } from '../components/admin/AdminOpsTab';
import { AdminCostAnalyticsTab } from '../components/admin/AdminCostAnalyticsTab';
import { AdminCommsTab } from '../components/admin/AdminCommsTab';
import { VerdictAccuracy } from '../components/admin/VerdictAccuracy';
import { AdminModals } from '../components/admin/AdminModals';

const ADMIN_EMAILS = ['biddingplatformai@gmail.com'];
const LOG_PAGE_SIZE = 50;

export function Admin() {
  const { user } = useAuth();

  // Tab State
  const [activeTab, setActiveTab] = useState('overview'); // overview | customers | plans | blogs | ops | logs
  const [opsRefreshToken, setOpsRefreshToken] = useState(0);

  // Metrics
  const [metrics, setMetrics] = useState(null);
  const [metricsLoading, setMetricsLoading] = useState(true);
  const [metricsError, setMetricsError] = useState(null);

  // Customers CRM State
  const [tenants, setTenants] = useState([]);
  const [tenantsTotal, setTenantsTotal] = useState(0);
  const [tenantsPage, setTenantsPage] = useState(1);
  const [tenantsSearch, setTenantsSearch] = useState('');
  const [tenantsFilter, setTenantsFilter] = useState('all'); // all | active | suspended
  const [tenantsLoading, setTenantsLoading] = useState(false);
  const [tenantsError, setTenantsError] = useState(null);

  // Selected Tenant Dossier & Modals
  const [selectedTenantDossier, setSelectedTenantDossier] = useState(null);
  const [dossierLoading, setDossierLoading] = useState(false);
  const [creditModalTenant, setCreditModalTenant] = useState(null);
  const [creditDelta, setCreditDelta] = useState(100);
  const [creditReason, setCreditReason] = useState('');
  const [creditKey, setCreditKey] = useState(null);
  const [creditSubmitting, setCreditSubmitting] = useState(false);

  // Plan Edit / Create State
  const [plans, setPlans] = useState([]);
  const [plansLoading, setPlansLoading] = useState(false);
  const [plansError, setPlansError] = useState(null);
  const [editingPlan, setEditingPlan] = useState(null);
  const [planForm, setPlanForm] = useState(null);
  const [newFeatureText, setNewFeatureText] = useState('');
  const [planSaveSubmitting, setPlanSaveSubmitting] = useState(false);

  // Audit & Email Logs State
  const [logSubTab, setLogSubTab] = useState('audit'); // audit | email
  const [auditLogs, setAuditLogs] = useState([]);
  const [emailLogs, setEmailLogs] = useState([]);
  const [logsPage, setLogsPage] = useState(1);
  const [logsTotal, setLogsTotal] = useState(0);
  const [logsLoading, setLogsLoading] = useState(false);
  const [logsError, setLogsError] = useState(null);
  const [logSearch, setLogSearch] = useState('');

  // Toast with proper timer cleanup
  const [toast, setToast] = useState(null);
  const toastTimerRef = useRef(null);
  const [copiedKey, setCopiedKey] = useState(null);

  const showToast = useCallback((message, type = 'success') => {
    setToast({ message, type });
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    toastTimerRef.current = setTimeout(() => setToast(null), 3500);
  }, []);

  useEffect(() => () => {
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
  }, []);

  const copyToClipboard = (text, key) => {
    navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 1500);
  };

  // ── Fetch Operations ──────────────────────────────────────────────────
  const fetchMetrics = useCallback(async () => {
    try {
      setMetricsLoading(true);
      const res = await api.getAdminMetrics();
      setMetrics(res || null);
      setMetricsError(null);
    } catch (err) {
      setMetrics(null);
      setMetricsError(err.message || 'Request failed');
    } finally {
      setMetricsLoading(false);
    }
  }, []);

  const fetchTenants = useCallback(async () => {
    try {
      setTenantsLoading(true);
      const res = await api.getAdminTenants({
        search: tenantsSearch,
        filter: tenantsFilter,
        page: tenantsPage,
        limit: 20,
      });
      const list = res?.items || res?.tenants || [];
      setTenants(Array.isArray(list) ? list : []);
      setTenantsTotal(res?.total ?? list.length);
      setTenantsError(null);
    } catch (err) {
      setTenants([]);
      setTenantsTotal(0);
      setTenantsError(err.message || 'Request failed');
    } finally {
      setTenantsLoading(false);
    }
  }, [tenantsSearch, tenantsFilter, tenantsPage]);

  const fetchPlans = useCallback(async () => {
    try {
      setPlansLoading(true);
      const res = await api.getAdminPlans();
      setPlans(Array.isArray(res) ? res : []);
      setPlansError(null);
    } catch (err) {
      setPlans([]);
      setPlansError(err.message || 'Request failed');
    } finally {
      setPlansLoading(false);
    }
  }, []);

  const fetchLogs = useCallback(async () => {
    try {
      setLogsLoading(true);
      if (logSubTab === 'audit') {
        const res = await api.getAdminAuditLogs({ page: logsPage, search: logSearch, limit: LOG_PAGE_SIZE });
        setAuditLogs(Array.isArray(res?.items) ? res.items : []);
        setLogsTotal(res?.total ?? 0);
      } else {
        const res = await api.getAdminEmailLogs({ page: logsPage, search: logSearch, limit: LOG_PAGE_SIZE });
        setEmailLogs(Array.isArray(res?.items) ? res.items : []);
        setLogsTotal(res?.total ?? 0);
      }
      setLogsError(null);
    } catch (err) {
      setLogsError(err.message || 'Request failed');
    } finally {
      setLogsLoading(false);
    }
  }, [logSubTab, logSearch, logsPage]);

  useEffect(() => {
    fetchMetrics();
  }, [fetchMetrics]);

  useEffect(() => {
    if (activeTab === 'customers') {
      fetchTenants();
      if (!plans.length) fetchPlans();
    }
    if (activeTab === 'plans') fetchPlans();
    if (activeTab === 'logs') fetchLogs();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeTab, fetchTenants, fetchPlans, fetchLogs]);

  // ── CRM Handlers ──────────────────────────────────────────────────────
  const handleChangeTenantTier = async (tenant, newTier) => {
    try {
      await api.updateAdminTenantPlan(tenant.id, newTier);
      showToast(`Updated ${tenant.company_name || tenant.name} to ${newTier}`);
      fetchTenants();
    } catch (err) {
      showToast(err.message || 'Failed to update tenant tier', 'error');
    }
  };

  const handleToggleTenantStatus = async (tenant) => {
    try {
      await api.updateAdminTenantStatus(tenant.id, !tenant.is_active);
      showToast(`${tenant.company_name || tenant.name} ${tenant.is_active ? 'suspended' : 'reactivated'}`);
      fetchTenants();
      fetchMetrics();
    } catch (err) {
      showToast(err.message || 'Failed to update tenant status', 'error');
    }
  };

  const openCreditModal = (tenant) => {
    setCreditKey(tenant ? crypto.randomUUID() : null);
    setCreditDelta(100);
    setCreditReason('');
    setCreditModalTenant(tenant);
  };

  const handleGrantCredits = async (e) => {
    e.preventDefault();
    if (!creditModalTenant || !Number(creditDelta) || !creditKey) return;
    setCreditSubmitting(true);
    try {
      const res = await api.grantAdminCredits(creditModalTenant.id, Number(creditDelta), creditReason, creditKey);
      showToast(
        `${Number(creditDelta) > 0 ? 'Added' : 'Removed'} ${Math.abs(Number(creditDelta))} credits for ${creditModalTenant.company_name || creditModalTenant.name}. ` +
          `Balance ${res?.old_balance} → ${res?.new_balance} credits.`,
      );
      setCreditModalTenant(null);
      setCreditReason('');
      fetchTenants();
      fetchMetrics();
    } catch (err) {
      showToast(err.message || 'Failed to grant credits', 'error');
    } finally {
      setCreditSubmitting(false);
    }
  };

  const handleInspectDossier = async (tenantId) => {
    setDossierLoading(true);
    try {
      const res = await api.getAdminTenantDossier(tenantId);
      if (res) setSelectedTenantDossier(res);
    } catch (err) {
      showToast(err.message || 'Failed to load full tenant dossier', 'error');
    } finally {
      setDossierLoading(false);
    }
  };

  const handleRepairLedger = async (tenantId, reason, expectedDiff) => {
    try {
      await api.repairAdminTenantLedger(tenantId, reason, expectedDiff);
      showToast('Ledger repair entry posted.');
      await handleInspectDossier(tenantId);
      fetchMetrics();
      fetchTenants();
    } catch (err) {
      showToast(err.message || 'Ledger repair failed', 'error');
    }
  };

  // ── Plans Engine Handlers ─────────────────────────────────────────────
  const handleSavePlan = async (e) => {
    e.preventDefault();
    if (!planForm) return;
    setPlanSaveSubmitting(true);
    try {
      if (editingPlan) {
        await api.updateAdminPlan(planForm.id, planForm);
        showToast(`Saved changes to "${planForm.name}"`);
      } else {
        await api.createAdminPlan(planForm);
        showToast(`Published new plan "${planForm.name}"`);
      }
      setPlanForm(null);
      setEditingPlan(null);
      fetchPlans();
    } catch (err) {
      showToast(err.message || 'Failed to save plan', 'error');
    } finally {
      setPlanSaveSubmitting(false);
    }
  };

  const handleRefresh = () => {
    fetchMetrics();
    if (activeTab === 'customers') fetchTenants();
    if (activeTab === 'plans') fetchPlans();
    if (activeTab === 'logs') fetchLogs();
    if (activeTab === 'ops') setOpsRefreshToken((n) => n + 1);
    if (activeTab === 'costs') setOpsRefreshToken((n) => n + 1);
    if (activeTab === 'comms') setOpsRefreshToken((n) => n + 1);
    showToast('Refreshed from live database');
  };

  // ── Role Authorization Guard (matches backend require_admin_user) ─────
  const emailLower = (user?.email || '').toLowerCase();
  const isAdmin = Boolean(
    user &&
      !user.is_anonymous &&
      (user.role === 'admin' || user.role === 'superadmin' || (user.email_verified && ADMIN_EMAILS.includes(emailLower))),
  );

  if (!isAdmin) {
    return (
      <div
        className="animate-in"
        style={{
          minHeight: '75vh',
          display: 'flex',
          flexDirection: 'column',
          alignItems: 'center',
          justifyContent: 'center',
          textAlign: 'center',
          padding: 24,
        }}
      >
        <div className="surface-card" style={{ maxWidth: 480, padding: 36 }}>
          <div
            style={{
              width: 56,
              height: 56,
              borderRadius: '50%',
              background: 'rgba(239, 68, 68, 0.12)',
              color: '#ef4444',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              margin: '0 auto 16px',
            }}
          >
            <Lock size={26} />
          </div>
          <h2 style={{ fontSize: 20, fontWeight: 800, marginBottom: 8, color: 'var(--text-primary)' }}>
            403 — Administrative Credentials Required
          </h2>
          <p style={{ fontSize: 13, color: 'var(--text-secondary)', lineHeight: 1.5, marginBottom: 24 }}>
            The <strong>Admin Control Center</strong> is restricted to authorized platform operators.
            Your current account ({user?.email || 'Authenticated User'}) lacks administrative privileges.
          </p>
          <div style={{ display: 'flex', gap: 12, justifyContent: 'center' }}>
            <Link to="/today" className="btn btn-secondary" style={{ textDecoration: 'none' }}>
              Return to Today
            </Link>
            <Link to="/login" className="btn btn-primary" style={{ textDecoration: 'none' }}>
              Switch Account
            </Link>
          </div>
        </div>
      </div>
    );
  }

  const tabs = [
    { id: 'overview', label: 'Overview', icon: LayoutDashboard },
    { id: 'costs', label: 'Cost Analytics', icon: BarChart3 },
    { id: 'customers', label: 'Customers', icon: Users, badge: tenantsTotal ? `${tenantsTotal}` : null },
    { id: 'plans', label: 'Plans & Pricing', icon: CreditCard },
    { id: 'blogs', label: 'Blog Posts', icon: BookOpen, badge: metrics?.blog_published ? `${metrics.blog_published}` : null },
    { id: 'ops', label: 'Ops & Health', icon: Activity, badge: metrics?.failed_jobs > 0 ? `${metrics.failed_jobs}!` : null, alert: metrics?.failed_jobs > 0 },
    { id: 'accuracy', label: 'Verdict accuracy', icon: CheckCircle2 },
    { id: 'comms', label: 'Comms & WhatsApp', icon: MessageSquare },
    { id: 'logs', label: 'Logs & Email', icon: Terminal },
  ];

  // ── Main Admin UI ────────────────────────────────────────────────────
  return (
    <div className="animate-in" style={{ padding: '24px 28px 80px', maxWidth: 1400, margin: '0 auto' }}>
      {/* Toast Notification */}
      {toast && (
        <div
          role="status"
          aria-live="polite"
          style={{
            position: 'fixed',
            top: 24,
            right: 28,
            zIndex: 9999,
            padding: '12px 18px',
            borderRadius: 10,
            background: toast.type === 'error' ? '#ef4444' : '#10b981',
            color: '#FFFFFF',
            fontSize: 13,
            fontWeight: 700,
            boxShadow: '0 8px 30px rgba(0,0,0,0.3)',
            display: 'flex',
            alignItems: 'center',
            gap: 10,
          }}
        >
          {toast.type === 'error' ? <AlertCircle size={16} /> : <CheckCircle2 size={16} />}
          <span>{toast.message}</span>
        </div>
      )}

      {/* Header */}
      <PageHeader
        title="Admin Control Center"
        subtitle="Revenue, customers, pricing, blog, operations health, and audit logs from the live database."
        badge="BIDBHARO OPS"
        breadcrumbs={[
          { label: 'Today', to: '/today' },
          { label: 'Admin' },
        ]}
        actions={
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <button
              type="button"
              onClick={handleRefresh}
              className="btn btn-secondary"
              style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12 }}
              disabled={metricsLoading}
            >
              <RefreshCw size={13} className={metricsLoading ? 'spin' : ''} />
              <span>Refresh</span>
            </button>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 6,
                padding: '6px 12px',
                borderRadius: 8,
                background: 'var(--navy-wash, rgba(1, 61, 141, 0.10))',
                border: '1px solid var(--border-subtle)',
                color: 'var(--accent-primary)',
                fontSize: 12,
                fontWeight: 700,
                fontFamily: 'var(--font-mono)',
              }}
            >
              <Shield size={13} />
              <span>{(user.role || 'ADMIN').toUpperCase()}</span>
            </div>
          </div>
        }
      />

      {/* Navigation Sub-Tabs */}
      <div
        role="tablist"
        aria-label="Admin sections"
        style={{
          display: 'flex',
          gap: 6,
          background: 'var(--bg-elevated)',
          padding: 4,
          borderRadius: 12,
          border: '1px solid var(--border-subtle)',
          marginBottom: 24,
          overflowX: 'auto',
        }}
      >
        {tabs.map((tab) => {
          const Icon = tab.icon;
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={isActive}
              onClick={() => setActiveTab(tab.id)}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 8,
                padding: '9px 16px',
                borderRadius: 9,
                border: 'none',
                background: isActive ? 'var(--accent-primary)' : 'transparent',
                color: isActive ? '#FFFFFF' : 'var(--text-secondary)',
                fontSize: 12.5,
                fontWeight: isActive ? 700 : 500,
                cursor: 'pointer',
                whiteSpace: 'nowrap',
                transition: 'all 120ms ease',
              }}
            >
              <Icon size={14} />
              <span>{tab.label}</span>
              {tab.badge && (
                <span
                  style={{
                    padding: '1px 6px',
                    borderRadius: 999,
                    fontSize: 10,
                    fontWeight: 700,
                    background: tab.alert ? '#ef4444' : isActive ? 'rgba(255,255,255,0.25)' : 'var(--bg-surface)',
                    color: tab.alert || isActive ? '#FFFFFF' : 'var(--text-primary)',
                    fontFamily: 'var(--font-mono)',
                  }}
                >
                  {tab.badge}
                </span>
              )}
            </button>
          );
        })}
      </div>

      {/* ── TAB 1: OVERVIEW ─────────────────────────────────────────────── */}
      {activeTab === 'overview' && (
        <AdminOverviewTab
          metrics={metrics}
          loading={metricsLoading}
          error={metricsError}
          onRetry={fetchMetrics}
          onNavigateTab={setActiveTab}
        />
      )}

      {/* ── TAB 2: CUSTOMERS ────────────────────────────────────────────── */}
      {activeTab === 'customers' && (
        <AdminCustomersTab
          tenantsSearch={tenantsSearch}
          setTenantsSearch={setTenantsSearch}
          tenantsFilter={tenantsFilter}
          setTenantsFilter={setTenantsFilter}
          setTenantsPage={setTenantsPage}
          fetchTenants={fetchTenants}
          tenantsLoading={tenantsLoading}
          tenantsError={tenantsError}
          tenants={tenants}
          tenantsTotal={tenantsTotal}
          tenantsPage={tenantsPage}
          plans={plans}
          copyToClipboard={copyToClipboard}
          copiedKey={copiedKey}
          handleChangeTenantTier={handleChangeTenantTier}
          setCreditModalTenant={openCreditModal}
          handleInspectDossier={handleInspectDossier}
          handleToggleTenantStatus={handleToggleTenantStatus}
        />
      )}

      {/* ── TAB 3: PLANS & PRICING ENGINE ───────────────────────────────── */}
      {activeTab === 'plans' && (
        plansLoading && !plans.length ? (
          <div className="surface-card" style={{ padding: 28, textAlign: 'center', fontSize: 13, color: 'var(--text-secondary)' }}>
            <RefreshCw size={16} className="spin" style={{ margin: '0 auto 6px' }} />
            <div>Loading plans...</div>
          </div>
        ) : plansError ? (
          <div className="surface-card" role="alert" style={{ padding: 24, color: '#ef4444', fontSize: 13, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
            <span>Could not load plans: {plansError}</span>
            <button type="button" className="btn btn-secondary" onClick={fetchPlans}>Retry</button>
          </div>
        ) : (
          <AdminPlansTab
            plans={plans}
            setEditingPlan={setEditingPlan}
            editingPlan={editingPlan}
            planForm={planForm}
            setPlanForm={setPlanForm}
            newFeatureText={newFeatureText}
            setNewFeatureText={setNewFeatureText}
            handleSavePlan={handleSavePlan}
            planSaveSubmitting={planSaveSubmitting}
            showToast={showToast}
            fetchPlans={fetchPlans}
          />
        )
      )}

      {/* ── TAB 4: BLOG POSTS CMS ───────────────────────────────────────── */}
      {activeTab === 'blogs' && <AdminBlogsTab showToast={showToast} />}

      {/* ── TAB 5: OPERATIONS & LEDGER HEALTH ───────────────────────────── */}
      {activeTab === 'ops' && <AdminOpsTab showToast={showToast} refreshToken={opsRefreshToken} />}

      {/* ── TAB 5b: LIVE COST ANALYTICS & BUDGET GOVERNOR ───────────────── */}
      {activeTab === 'costs' && <AdminCostAnalyticsTab refreshToken={opsRefreshToken} />}

      {/* ── TAB 5c: CAMPAIGNS, BROADCAST & WHATSAPP CENTER ─────────────── */}
      {activeTab === 'accuracy' && <VerdictAccuracy />}
      {activeTab === 'comms' && <AdminCommsTab showToast={showToast} refreshToken={opsRefreshToken} />}

      {/* ── TAB 6: AUDIT TRAIL & EMAIL LOGS ─────────────────────────────── */}
      {activeTab === 'logs' && (
        <AdminLogsTab
          logSubTab={logSubTab}
          setLogSubTab={setLogSubTab}
          logSearch={logSearch}
          setLogSearch={setLogSearch}
          logsPage={logsPage}
          setLogsPage={setLogsPage}
          logsTotal={logsTotal}
          logsError={logsError}
          fetchLogs={fetchLogs}
          logsLoading={logsLoading}
          auditLogs={auditLogs}
          emailLogs={emailLogs}
        />
      )}

      {dossierLoading && (
        <div
          style={{
            position: 'fixed',
            bottom: 24,
            right: 28,
            zIndex: 9998,
            padding: '10px 14px',
            borderRadius: 8,
            background: 'var(--bg-elevated)',
            border: '1px solid var(--border-subtle)',
            fontSize: 12,
            display: 'flex',
            alignItems: 'center',
            gap: 8,
          }}
        >
          <RefreshCw size={13} className="spin" /> Loading contractor dossier...
        </div>
      )}

      {/* Shared Modals */}
      <AdminModals
        creditModalTenant={creditModalTenant}
        setCreditModalTenant={openCreditModal}
        creditDelta={creditDelta}
        setCreditDelta={setCreditDelta}
        creditReason={creditReason}
        setCreditReason={setCreditReason}
        handleGrantCredits={handleGrantCredits}
        creditSubmitting={creditSubmitting}
        selectedTenantDossier={selectedTenantDossier}
        setSelectedTenantDossier={setSelectedTenantDossier}
        handleRepairLedger={handleRepairLedger}
      />
    </div>
  );
}

export default Admin;
