import React, { useState, useEffect, useCallback } from 'react';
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
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { PageHeader } from '../components/common/PageHeader';
import api from '../services/api';

import { AdminOverviewTab } from '../components/admin/AdminOverviewTab';
import { AdminCustomersTab } from '../components/admin/AdminCustomersTab';
import { AdminPlansTab } from '../components/admin/AdminPlansTab';
import { AdminLogsTab } from '../components/admin/AdminLogsTab';
import { AdminBlogsTab } from '../components/admin/AdminBlogsTab';
import { AdminModals } from '../components/admin/AdminModals';

const ADMIN_EMAILS = [
  'biddingplatformai@gmail.com',
  'admin@bidkaro.com',
  'director@shivalikinfra.in',
  'director@larsen-infra.in',
];

export function Admin() {
  const { user } = useAuth();

  // Tab State
  const [activeTab, setActiveTab] = useState('overview'); // overview | customers | plans | logs

  // Data states
  const [metrics, setMetrics] = useState(null);
  const [metricsLoading, setMetricsLoading] = useState(true);
  const [metricsError, setMetricsError] = useState(null);

  // Customers CRM State
  const [tenants, setTenants] = useState([]);
  const [tenantsTotal, setTenantsTotal] = useState(0);
  const [tenantsPage, setTenantsPage] = useState(1);
  const [tenantsSearch, setTenantsSearch] = useState('');
  const [tenantsFilter, setTenantsFilter] = useState('all'); // all | active | suspended | paid
  const [tenantsLoading, setTenantsLoading] = useState(false);

  // Selected Tenant Dossier & Modals
  const [selectedTenantDossier, setSelectedTenantDossier] = useState(null);
  const [dossierLoading, setDossierLoading] = useState(false);
  const [creditModalTenant, setCreditModalTenant] = useState(null);
  const [creditDelta, setCreditDelta] = useState(100);
  const [creditReason, setCreditReason] = useState('');
  // One idempotency key per open credit dialog: a double-click or retry is replayed, never applied twice.
  const [creditKey, setCreditKey] = useState(null);
  const [creditSubmitting, setCreditSubmitting] = useState(false);

  // Plan Edit / Create State
  const [plans, setPlans] = useState([]);
  const [plansLoading, setPlansLoading] = useState(false);
  const [editingPlan, setEditingPlan] = useState(null);
  const [planForm, setPlanForm] = useState(null);
  const [newFeatureText, setNewFeatureText] = useState('');
  const [planSaveSubmitting, setPlanSaveSubmitting] = useState(false);

  // Audit Logs State
  const [logSubTab, setLogSubTab] = useState('audit'); // audit | email
  const [auditLogs, setAuditLogs] = useState([]);
  const [emailLogs, setEmailLogs] = useState([]);
  const [logsLoading, setLogsLoading] = useState(false);
  const [logSearch, setLogSearch] = useState('');

  // Toast notification
  const [toast, setToast] = useState(null);
  const [copiedKey, setCopiedKey] = useState(null);

  const showToast = (message, type = 'success') => {
    setToast({ message, type });
    setTimeout(() => setToast(null), 3000);
  };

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
      const list = res?.items || res?.tenants;
      if (Array.isArray(list)) {
        setTenants(list);
        setTenantsTotal(res.total || list.length);
      }
    } catch (err) {
      console.warn('Tenants list fallback:', err.message);
      setTenants([]);
      setTenantsTotal(0);
    } finally {
      setTenantsLoading(false);
    }
  }, [tenantsSearch, tenantsFilter, tenantsPage]);

  const fetchPlans = useCallback(async () => {
    try {
      setPlansLoading(true);
      const res = await api.getAdminPlans();
      setPlans(Array.isArray(res) ? res : []);
    } catch (err) {
      setPlans([]);
      showToast(`Plans could not be loaded: ${err.message || 'request failed'}`, 'error');
    } finally {
      setPlansLoading(false);
    }
  }, []);

  const fetchLogs = useCallback(async () => {
    try {
      setLogsLoading(true);
      if (logSubTab === 'audit') {
        const res = await api.getAdminAuditLogs({ search: logSearch, limit: 50 });
        const list = res?.items || res?.logs;
        if (Array.isArray(list)) setAuditLogs(list);
      } else {
        const res = await api.getAdminEmailLogs({ search: logSearch, limit: 50 });
        const list = res?.items || res?.logs;
        if (Array.isArray(list)) setEmailLogs(list);
      }
    } catch (err) {
      console.warn('Logs API fallback:', err.message);
    } finally {
      setLogsLoading(false);
    }
  }, [logSubTab, logSearch]);

  // Initial load
  useEffect(() => {
    fetchMetrics();
  }, [fetchMetrics]);

  useEffect(() => {
    if (activeTab === 'customers') fetchTenants();
    if (activeTab === 'plans') fetchPlans();
    if (activeTab === 'logs') fetchLogs();
  }, [activeTab, fetchTenants, fetchPlans, fetchLogs]);

  // ── CRM Handlers ──────────────────────────────────────────────────────
  const handleChangeTenantTier = async (tenant, newTier) => {
    try {
      await api.updateAdminTenantPlan(tenant.id, newTier);
      showToast(`Updated ${tenant.company_name || tenant.name} to ${newTier}`);
      fetchTenants();
    } catch (err) {
      showToast('Failed to update tenant tier', 'error');
    }
  };

  const handleToggleTenantStatus = async (tenant) => {
    try {
      await api.updateAdminTenantStatus(tenant.id, !tenant.is_active);
      showToast(`${tenant.company_name || tenant.name} ${tenant.is_active ? 'suspended' : 'reactivated'}`);
      fetchTenants();
    } catch (err) {
      showToast('Failed to update tenant status', 'error');
    }
  };

  const openCreditModal = (tenant) => {
    setCreditKey(tenant ? crypto.randomUUID() : null);
    setCreditModalTenant(tenant);
  };

  const handleGrantCredits = async (e) => {
    e.preventDefault();
    if (!creditModalTenant || !creditDelta || !creditKey) return;
    setCreditSubmitting(true);
    try {
      const res = await api.grantAdminCredits(creditModalTenant.id, creditDelta, creditReason, creditKey);
      showToast(
        `${creditDelta > 0 ? 'Added' : 'Removed'} ${Math.abs(creditDelta)} credits for ${creditModalTenant.company_name || creditModalTenant.name}. ` +
          `Balance ${res?.old_balance} to ${res?.new_balance} credits.`,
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
      if (res) {
        setSelectedTenantDossier(res);
      }
    } catch (err) {
      showToast('Failed to load full tenant dossier', 'error');
    } finally {
      setDossierLoading(false);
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

  // ── Role Authorization Guard ──────────────────────────────────────────
  const isAdmin = user && (user.role === 'admin' || ADMIN_EMAILS.includes(user.email));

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
            The <strong>Executive Admin Control Center</strong> is restricted to authorized platform operators.
            Your current account ({user?.email || 'Authenticated User'}) lacks administrative privileges.
          </p>
          <div style={{ display: 'flex', gap: 12, justifyContent: 'center' }}>
            <a href="/workspace" className="btn btn-secondary" style={{ textDecoration: 'none' }}>
              Return to Workspace
            </a>
            <a href="/login" className="btn btn-primary" style={{ textDecoration: 'none' }}>
              Switch Account
            </a>
          </div>
        </div>
      </div>
    );
  }

  // ── Main Admin UI ────────────────────────────────────────────────────
  return (
    <div className="animate-in" style={{ padding: '24px 28px 80px', maxWidth: 1400, margin: '0 auto' }}>
      {/* Toast Notification */}
      {toast && (
        <div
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
        title="Executive Admin Control Center"
        subtitle="Revenue, customers, packs and logs from the live database."
        badge="ENTERPRISE OPS"
        breadcrumbs={[
          { label: 'Workspace', to: '/workspace' },
          { label: 'Admin Operations' },
        ]}
        actions={
          <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <button
              onClick={() => {
                fetchMetrics();
                if (activeTab === 'customers') fetchTenants();
                if (activeTab === 'plans') fetchPlans();
                if (activeTab === 'logs') fetchLogs();
                showToast('Telemetry refreshed from live database');
              }}
              className="btn btn-secondary"
              style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12 }}
              disabled={metricsLoading}
            >
              <RefreshCw size={13} className={metricsLoading ? 'spin' : ''} />
              <span>Refresh Metrics</span>
            </button>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 6,
                padding: '6px 12px',
                borderRadius: 8,
                background: 'rgba(139, 92, 246, 0.12)',
                border: '1px solid rgba(139, 92, 246, 0.28)',
                color: '#a78bfa',
                fontSize: 12,
                fontWeight: 700,
                fontFamily: 'var(--font-mono)',
              }}
            >
              <Shield size={13} />
              <span>SUPERADMIN ACCESS</span>
            </div>
          </div>
        }
      />

      {/* Navigation Sub-Tabs */}
      <div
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
        {[
          { id: 'overview', label: 'Overview', icon: LayoutDashboard },
          { id: 'customers', label: 'Customer CRM', icon: Users, badge: tenantsTotal ? `${tenantsTotal}` : null },
          { id: 'plans', label: 'Plans & Pricing Engine', icon: CreditCard },
          { id: 'blogs', label: 'Blog Posts', icon: BookOpen },
          { id: 'logs', label: 'Audit Trail & Brevo Logs', icon: Terminal },
        ].map((tab) => {
          const Icon = tab.icon;
          const isActive = activeTab === tab.id;
          return (
            <button
              key={tab.id}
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
                    background: isActive ? 'rgba(255,255,255,0.25)' : 'var(--bg-surface)',
                    color: isActive ? '#FFFFFF' : 'var(--text-primary)',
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

      {/* ── TAB 1: OVERVIEW & UNIT ECONOMICS ─────────────────────────────── */}
      {activeTab === 'overview' && !metricsLoading && (
        <AdminOverviewTab metrics={metrics} error={metricsError} onRetry={fetchMetrics} />
      )}

      {/* ── TAB 2: CUSTOMER CRM & TENANTS ───────────────────────────────── */}
      {activeTab === 'customers' && (
        <AdminCustomersTab
          tenantsSearch={tenantsSearch}
          setTenantsSearch={setTenantsSearch}
          setTenantsPage={setTenantsPage}
          fetchTenants={fetchTenants}
          tenantsLoading={tenantsLoading}
          tenants={tenants}
          tenantsTotal={tenantsTotal}
          tenantsPage={tenantsPage}
          copyToClipboard={copyToClipboard}
          copiedKey={copiedKey}
          handleChangeTenantTier={handleChangeTenantTier}
          setCreditModalTenant={openCreditModal}
          handleInspectDossier={handleInspectDossier}
          handleToggleTenantStatus={handleToggleTenantStatus}
        />
      )}

      {/* ── TAB 3: DYNAMIC PLANS & PRICING ENGINE ────────────────────────── */}
      {activeTab === 'plans' && (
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
      )}

      {/* ── TAB 4: BLOG POSTS CMS ───────────────────────────────────────── */}
      {activeTab === 'blogs' && (
        <AdminBlogsTab showToast={showToast} />
      )}

      {/* ── TAB 6: AUDIT TRAIL & LOGS ───────────────────────────────────── */}
      {activeTab === 'logs' && (
        <AdminLogsTab
          logSubTab={logSubTab}
          setLogSubTab={setLogSubTab}
          logSearch={logSearch}
          setLogSearch={setLogSearch}
          fetchLogs={fetchLogs}
          logsLoading={logsLoading}
          auditLogs={auditLogs}
          emailLogs={emailLogs}
        />
      )}

      {/* Shared Modals Sheet */}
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
      />
    </div>
  );
}

export default Admin;
