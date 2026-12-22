import React from 'react';
import {
  Search,
  RefreshCw,
  Check,
  Copy,
  Zap,
  Eye,
  Lock,
  Unlock,
  X,
} from 'lucide-react';

const PAGE_SIZE = 20;

export function AdminCustomersTab({
  tenantsSearch,
  setTenantsSearch,
  tenantsFilter,
  setTenantsFilter,
  setTenantsPage,
  fetchTenants,
  tenantsLoading,
  tenantsError,
  tenants,
  tenantsTotal,
  tenantsPage,
  plans = [],
  copyToClipboard,
  copiedKey,
  handleChangeTenantTier,
  setCreditModalTenant,
  handleInspectDossier,
  handleToggleTenantStatus,
}) {
  const totalPages = Math.max(1, Math.ceil((tenantsTotal || 0) / PAGE_SIZE));
  const tierOptions = [
    { id: 'free', name: 'Free Trial (25 credits)' },
    ...plans.map((p) => ({ id: p.id || p.tier_id, name: p.name })).filter((p) => p.id && p.id !== 'free'),
  ];

  const onConfirmToggle = (t) => {
    const action = t.is_active ? 'Suspend' : 'Reactivate';
    const label = t.company_name || t.name;
    if (window.confirm(`${action} "${label}"? ${t.is_active ? 'Users in this company will be blocked from signing in.' : 'Access will be restored.'}`)) {
      handleToggleTenantStatus(t);
    }
  };

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      {/* Search & Status Filters Bar */}
      <div
        className="surface-card"
        style={{
          padding: '12px 16px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 14,
          flexWrap: 'wrap',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flex: '1 1 260px' }}>
          <Search size={16} color="var(--text-tertiary)" />
          <input
            type="text"
            placeholder="Search by company name or owner email..."
            aria-label="Search contractors"
            value={tenantsSearch}
            onChange={(e) => setTenantsSearch(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                setTenantsPage(1);
                fetchTenants();
              }
            }}
            style={{
              width: '100%',
              background: 'transparent',
              border: 'none',
              outline: 'none',
              fontSize: 13,
              color: 'var(--text-primary)',
            }}
          />
          {tenantsSearch && (
            <button
              type="button"
              onClick={() => {
                setTenantsSearch('');
                setTenantsPage(1);
              }}
              aria-label="Clear search"
              style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-tertiary)', padding: 2 }}
            >
              <X size={14} />
            </button>
          )}
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
          {['all', 'active', 'suspended'].map((status) => (
            <button
              key={status}
              type="button"
              onClick={() => {
                setTenantsFilter?.(status);
                setTenantsPage(1);
              }}
              className={`btn ${tenantsFilter === status ? 'btn-primary' : 'btn-secondary'}`}
              style={{ fontSize: 11.5, padding: '5px 11px', textTransform: 'capitalize' }}
            >
              {status}
            </button>
          ))}
          <button
            type="button"
            onClick={() => {
              setTenantsPage(1);
              fetchTenants();
            }}
            className="btn btn-secondary"
            style={{ fontSize: 12, padding: '5px 12px' }}
          >
            Apply
          </button>
        </div>
      </div>

      {tenantsError && (
        <div
          className="surface-card"
          role="alert"
          style={{
            padding: '12px 16px',
            borderColor: 'rgba(239, 68, 68, 0.35)',
            color: '#ef4444',
            fontSize: 13,
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: 12,
          }}
        >
          <span>Could not load contractors: {tenantsError}</span>
          <button type="button" className="btn btn-secondary" onClick={fetchTenants} style={{ fontSize: 12, padding: '5px 10px' }}>
            Retry
          </button>
        </div>
      )}

      {/* Tenants Table */}
      <div className="surface-card" style={{ padding: 0, overflow: 'hidden' }}>
        <div style={{ overflowX: 'auto' }}>
          <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', fontSize: 12.5 }}>
            <thead>
              <tr style={{ background: 'var(--bg-elevated)', borderBottom: '1px solid var(--border-subtle)', color: 'var(--text-secondary)' }}>
                <th style={{ padding: '12px 16px', fontWeight: 600 }}>Contractor / Company</th>
                <th style={{ padding: '12px 16px', fontWeight: 600 }}>Owner Contact</th>
                <th style={{ padding: '12px 16px', fontWeight: 600 }}>Plan Tier</th>
                <th style={{ padding: '12px 16px', fontWeight: 600 }}>Credit Balance</th>
                <th style={{ padding: '12px 16px', fontWeight: 600 }}>Tenders</th>
                <th style={{ padding: '12px 16px', fontWeight: 600 }}>Status</th>
                <th style={{ padding: '12px 16px', fontWeight: 600, textAlign: 'right' }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {tenantsLoading ? (
                <tr>
                  <td colSpan={7} style={{ padding: 40, textAlign: 'center', color: 'var(--text-secondary)' }}>
                    <RefreshCw size={18} className="spin" style={{ margin: '0 auto 8px' }} />
                    <div>Loading contractor directory...</div>
                  </td>
                </tr>
              ) : tenants.length === 0 ? (
                <tr>
                  <td colSpan={7} style={{ padding: 40, textAlign: 'center', color: 'var(--text-secondary)' }}>
                    No contractors found matching criteria.
                  </td>
                </tr>
              ) : (
                tenants.map((t) => {
                  const hasCurrentTier = tierOptions.some((o) => o.id === (t.plan_tier || 'free'));
                  return (
                    <tr key={t.id} style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                      <td style={{ padding: '14px 16px' }}>
                        <div style={{ fontWeight: 700, color: 'var(--text-primary)', marginBottom: 2 }}>
                          {t.company_name || t.name}
                        </div>
                        <div style={{ display: 'flex', alignItems: 'center', gap: 4, fontSize: 11, color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)' }}>
                          <span>{t.id.slice(0, 8)}...</span>
                          <button
                            type="button"
                            onClick={() => copyToClipboard(t.id, t.id)}
                            style={{ background: 'none', border: 'none', cursor: 'pointer', padding: 2, color: 'var(--text-tertiary)' }}
                            title="Copy Tenant UUID"
                            aria-label="Copy Tenant UUID"
                          >
                            {copiedKey === t.id ? <Check size={11} color="#10b981" /> : <Copy size={11} />}
                          </button>
                        </div>
                      </td>

                      <td style={{ padding: '14px 16px' }}>
                        <div style={{ color: 'var(--text-primary)' }}>{t.owner_email || '—'}</div>
                        {t.owner_name && <div style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>{t.owner_name}</div>}
                      </td>

                      <td style={{ padding: '14px 16px' }}>
                        <select
                          aria-label={`Plan tier for ${t.company_name || t.name}`}
                          value={t.plan_tier || 'free'}
                          onChange={(e) => handleChangeTenantTier(t, e.target.value)}
                          style={{
                            padding: '4px 8px',
                            background: 'var(--bg-elevated)',
                            border: '1px solid var(--border-subtle)',
                            borderRadius: 6,
                            color: 'var(--text-primary)',
                            fontSize: 12,
                            fontWeight: 600,
                            cursor: 'pointer',
                          }}
                        >
                          {!hasCurrentTier && <option value={t.plan_tier}>{t.plan_tier}</option>}
                          {tierOptions.map((o) => (
                            <option key={o.id} value={o.id}>{o.name}</option>
                          ))}
                        </select>
                      </td>

                      <td style={{ padding: '14px 16px', fontFamily: 'var(--font-mono)', fontWeight: 700 }}>
                        <span style={{ color: t.credit_balance > 0 ? '#10b981' : 'var(--status-warn-text)' }}>
                          {t.credit_balance} credits
                        </span>
                      </td>

                      <td style={{ padding: '14px 16px', fontFamily: 'var(--font-mono)' }}>
                        {t.tender_count || 0}
                      </td>

                      <td style={{ padding: '14px 16px' }}>
                        <span
                          style={{
                            padding: '2px 8px',
                            borderRadius: 999,
                            fontSize: 11,
                            fontWeight: 700,
                            background: t.is_active ? 'rgba(16, 185, 129, 0.12)' : 'rgba(239, 68, 68, 0.12)',
                            color: t.is_active ? '#10b981' : '#ef4444',
                            border: `1px solid ${t.is_active ? 'rgba(16, 185, 129, 0.25)' : 'rgba(239, 68, 68, 0.25)'}`,
                          }}
                        >
                          {t.is_active ? 'Active' : 'Suspended'}
                        </span>
                      </td>

                      <td style={{ padding: '14px 16px', textAlign: 'right' }}>
                        <div style={{ display: 'flex', gap: 6, justifyContent: 'flex-end' }}>
                          <button
                            type="button"
                            onClick={() => setCreditModalTenant(t)}
                            className="btn btn-secondary"
                            style={{ padding: '4px 8px', fontSize: 11, display: 'flex', alignItems: 'center', gap: 4 }}
                            title="Grant or deduct credits"
                          >
                            <Zap size={11} color="var(--accent-primary)" />
                            <span>Credits</span>
                          </button>

                          <button
                            type="button"
                            onClick={() => handleInspectDossier(t.id)}
                            className="btn btn-secondary"
                            style={{ padding: '4px 8px', fontSize: 11, display: 'flex', alignItems: 'center', gap: 4 }}
                            title="Inspect full customer profile & vault"
                          >
                            <Eye size={11} />
                            <span>Dossier</span>
                          </button>

                          <button
                            type="button"
                            onClick={() => onConfirmToggle(t)}
                            style={{
                              padding: '4px 8px',
                              fontSize: 11,
                              borderRadius: 6,
                              border: '1px solid var(--border-subtle)',
                              background: t.is_active ? 'rgba(239,68,68,0.1)' : 'rgba(16,185,129,0.1)',
                              color: t.is_active ? '#ef4444' : '#10b981',
                              cursor: 'pointer',
                            }}
                            title={t.is_active ? 'Suspend Account' : 'Reactivate Account'}
                            aria-label={t.is_active ? `Suspend ${t.company_name || t.name}` : `Reactivate ${t.company_name || t.name}`}
                          >
                            {t.is_active ? <Lock size={11} /> : <Unlock size={11} />}
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>

        {/* Pagination footer */}
        <div
          style={{
            padding: '12px 18px',
            borderTop: '1px solid var(--border-subtle)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            fontSize: 12,
            color: 'var(--text-secondary)',
            flexWrap: 'wrap',
            gap: 10,
          }}
        >
          <span>Showing {tenants.length} of {tenantsTotal} contractors</span>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <button
              type="button"
              disabled={tenantsPage <= 1}
              onClick={() => setTenantsPage((p) => Math.max(p - 1, 1))}
              className="btn btn-secondary"
              style={{ padding: '4px 10px', fontSize: 11 }}
            >
              Previous
            </button>
            <span style={{ padding: '4px 8px', fontFamily: 'var(--font-mono)' }}>
              Page {tenantsPage} of {totalPages}
            </span>
            <button
              type="button"
              disabled={tenantsPage >= totalPages}
              onClick={() => setTenantsPage((p) => p + 1)}
              className="btn btn-secondary"
              style={{ padding: '4px 10px', fontSize: 11 }}
            >
              Next
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
