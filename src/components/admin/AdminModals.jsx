import React, { useEffect, useState } from 'react';
import {
  Zap,
  X,
  Building2,
  FileText,
  Activity,
  AlertTriangle,
} from 'lucide-react';

export function AdminModals({
  creditModalTenant,
  setCreditModalTenant,
  creditDelta,
  setCreditDelta,
  creditReason,
  setCreditReason,
  handleGrantCredits,
  creditSubmitting,
  selectedTenantDossier,
  setSelectedTenantDossier,
  handleRepairLedger,
}) {
  const [repairReason, setRepairReason] = useState('');
  const [repairing, setRepairing] = useState(false);

  // Close topmost modal on Escape
  useEffect(() => {
    if (!creditModalTenant && !selectedTenantDossier) return undefined;
    const onKey = (e) => {
      if (e.key === 'Escape') {
        if (creditModalTenant) setCreditModalTenant(null);
        else if (selectedTenantDossier) setSelectedTenantDossier(null);
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [creditModalTenant, selectedTenantDossier, setCreditModalTenant, setSelectedTenantDossier]);

  const diff = Number(selectedTenantDossier?.tenant?.ledger_diff || 0);

  const onRepair = async (e) => {
    e.preventDefault();
    if (!handleRepairLedger || !selectedTenantDossier?.tenant?.id || repairReason.trim().length < 10) return;
    setRepairing(true);
    try {
      await handleRepairLedger(selectedTenantDossier.tenant.id, repairReason.trim(), diff);
      setRepairReason('');
    } finally {
      setRepairing(false);
    }
  };

  return (
    <>
      {/* ── MODAL: GRANT / DEDUCT CREDITS ─────────────────────────────────── */}
      {creditModalTenant && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="credit-modal-title"
          onClick={(e) => e.target === e.currentTarget && setCreditModalTenant(null)}
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0,0,0,0.65)',
            backdropFilter: 'blur(6px)',
            zIndex: 9999,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: 20,
          }}
        >
          <div
            className="surface-card animate-in"
            style={{ maxWidth: 440, width: '100%', padding: 26, position: 'relative' }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 16 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <Zap size={18} color="var(--accent-primary)" />
                <h3 id="credit-modal-title" style={{ fontSize: 16, fontWeight: 800, margin: 0 }}>Adjust Contractor Credits</h3>
              </div>
              <button
                type="button"
                aria-label="Close modal"
                onClick={() => setCreditModalTenant(null)}
                style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-secondary)' }}
              >
                <X size={16} />
              </button>
            </div>

            <p style={{ fontSize: 12.5, color: 'var(--text-secondary)', marginBottom: 16 }}>
              Organization: <strong>{creditModalTenant.company_name || creditModalTenant.name}</strong>
              <br />
              Current balance: <strong>{creditModalTenant.credit_balance} credits</strong>
            </p>

            <form onSubmit={handleGrantCredits} style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
              <div>
                <label htmlFor="admin-credit-delta" style={{ display: 'block', fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', marginBottom: 6 }}>
                  Credit Delta (Positive to add, Negative to deduct) *
                </label>
                <input
                  id="admin-credit-delta"
                  type="number"
                  value={creditDelta}
                  onChange={(e) => setCreditDelta(e.target.value === '' ? '' : parseInt(e.target.value, 10))}
                  required
                  style={{
                    width: '100%',
                    padding: '8px 12px',
                    background: 'var(--bg-elevated)',
                    border: '1px solid var(--border-strong)',
                    borderRadius: 8,
                    fontFamily: 'var(--font-mono)',
                    fontSize: 14,
                    color: Number(creditDelta) >= 0 ? '#10b981' : '#ef4444',
                    fontWeight: 700,
                    boxSizing: 'border-box',
                  }}
                />
              </div>

              <div>
                <label htmlFor="admin-credit-reason" style={{ display: 'block', fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', marginBottom: 6 }}>
                  Reason (at least 10 characters; shown on the customer&apos;s credit history) *
                </label>
                <textarea
                  id="admin-credit-reason"
                  value={creditReason}
                  onChange={(e) => setCreditReason(e.target.value)}
                  required
                  minLength={10}
                  rows={2}
                  style={{
                    width: '100%',
                    padding: '8px 12px',
                    background: 'var(--bg-elevated)',
                    border: '1px solid var(--border-strong)',
                    borderRadius: 8,
                    fontSize: 12.5,
                    color: 'var(--text-primary)',
                    resize: 'none',
                    boxSizing: 'border-box',
                  }}
                />
              </div>

              <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end', marginTop: 6 }}>
                <button type="button" onClick={() => setCreditModalTenant(null)} className="btn btn-secondary">
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={creditSubmitting || !Number(creditDelta) || (creditReason || '').trim().length < 10}
                  className="btn btn-primary"
                  style={{ minWidth: 120 }}
                >
                  {creditSubmitting ? 'Applying...' : 'Apply'}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}

      {/* ── MODAL: TENANT DOSSIER INSPECTOR ───────────────────────────────── */}
      {selectedTenantDossier && (
        <div
          role="dialog"
          aria-modal="true"
          aria-labelledby="dossier-modal-title"
          onClick={(e) => e.target === e.currentTarget && setSelectedTenantDossier(null)}
          style={{
            position: 'fixed',
            inset: 0,
            background: 'rgba(0,0,0,0.65)',
            backdropFilter: 'blur(6px)',
            zIndex: 9999,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            padding: 20,
          }}
        >
          <div
            className="surface-card animate-in"
            style={{
              maxWidth: 740,
              width: '100%',
              maxHeight: '90vh',
              overflowY: 'auto',
              padding: 28,
              position: 'relative',
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 20 }}>
              <div>
                <h3 id="dossier-modal-title" style={{ fontSize: 18, fontWeight: 800, margin: 0 }}>
                  Contractor Dossier: {selectedTenantDossier.tenant?.name}
                </h3>
                <span style={{ fontSize: 11, color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)' }}>
                  UUID: {selectedTenantDossier.tenant?.id}
                </span>
              </div>
              <button
                type="button"
                aria-label="Close dossier"
                onClick={() => setSelectedTenantDossier(null)}
                style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-secondary)' }}
              >
                <X size={18} />
              </button>
            </div>

            <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
              {/* Profile & Wallet summary */}
              <div
                style={{
                  display: 'grid',
                  gridTemplateColumns: 'repeat(auto-fit, minmax(135px, 1fr))',
                  gap: 10,
                  padding: 14,
                  background: 'var(--bg-elevated)',
                  borderRadius: 10,
                  fontSize: 12,
                }}
              >
                <div>
                  <div style={{ color: 'var(--text-tertiary)', marginBottom: 2 }}>Plan Tier</div>
                  <div style={{ fontWeight: 700, color: 'var(--text-primary)' }}>{selectedTenantDossier.tenant?.plan_tier}</div>
                </div>
                <div>
                  <div style={{ color: 'var(--text-tertiary)', marginBottom: 2 }}>Credit Balance</div>
                  <div style={{ fontWeight: 700, color: '#10b981', fontFamily: 'var(--font-mono)' }}>
                    {selectedTenantDossier.tenant?.credit_balance} credits
                    {selectedTenantDossier.tenant?.credits_owed > 0 && ` (owes ${selectedTenantDossier.tenant.credits_owed})`}
                  </div>
                </div>
                <div>
                  <div style={{ color: 'var(--text-tertiary)', marginBottom: 2 }}>Ledger Sum</div>
                  <div style={{ fontWeight: 700, color: diff === 0 ? '#10b981' : '#ef4444', fontFamily: 'var(--font-mono)' }}>
                    {selectedTenantDossier.tenant?.ledger_sum ?? '—'}
                  </div>
                </div>
                <div>
                  <div style={{ color: 'var(--text-tertiary)', marginBottom: 2 }}>Status</div>
                  <div style={{ fontWeight: 700, color: selectedTenantDossier.tenant?.is_active ? '#10b981' : '#ef4444' }}>
                    {selectedTenantDossier.tenant?.is_active ? 'Active' : 'Suspended'}
                  </div>
                </div>
                <div>
                  <div style={{ color: 'var(--text-tertiary)', marginBottom: 2 }}>Created</div>
                  <div style={{ fontWeight: 600 }}>
                    {selectedTenantDossier.tenant?.created_at
                      ? new Date(selectedTenantDossier.tenant.created_at).toLocaleDateString('en-IN')
                      : '—'}
                  </div>
                </div>
              </div>

              {/* Ledger mismatch repair control */}
              {diff !== 0 && handleRepairLedger && (
                <form
                  onSubmit={onRepair}
                  style={{
                    padding: 14,
                    borderRadius: 10,
                    background: 'rgba(239, 68, 68, 0.08)',
                    border: '1px solid rgba(239, 68, 68, 0.3)',
                    display: 'flex',
                    flexDirection: 'column',
                    gap: 10,
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12.5, fontWeight: 700, color: '#ef4444' }}>
                    <AlertTriangle size={15} />
                    <span>Wallet/Ledger mismatch detected: diff = {diff > 0 ? `+${diff}` : diff} credits</span>
                  </div>
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                    <input
                      type="text"
                      value={repairReason}
                      onChange={(e) => setRepairReason(e.target.value)}
                      placeholder="Repair reason (min 10 characters)"
                      minLength={10}
                      required
                      style={{
                        flex: '1 1 240px',
                        padding: '7px 10px',
                        borderRadius: 7,
                        border: '1px solid var(--border-strong)',
                        background: 'var(--bg-canvas)',
                        color: 'var(--text-primary)',
                        fontSize: 12.5,
                      }}
                    />
                    <button
                      type="submit"
                      className="btn btn-primary"
                      disabled={repairing || repairReason.trim().length < 10}
                      style={{ fontSize: 12 }}
                    >
                      {repairing ? 'Repairing...' : 'Post Ledger Repair'}
                    </button>
                  </div>
                </form>
              )}

              {/* Users */}
              <div>
                <h4 style={{ fontSize: 13, fontWeight: 700, marginBottom: 8 }}>
                  Users ({selectedTenantDossier.users?.length || 0})
                </h4>
                {!selectedTenantDossier.users?.length ? (
                  <p style={{ fontSize: 12, color: 'var(--text-tertiary)', margin: 0 }}>No users found.</p>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 4, fontSize: 12 }}>
                    {selectedTenantDossier.users.map((u) => (
                      <div key={u.id} style={{ padding: '6px 10px', background: 'var(--bg-elevated)', borderRadius: 6 }}>
                        <span style={{ fontWeight: 600 }}>{u.is_anonymous ? 'Guest' : u.email || u.display_name || u.id}</span>
                        <span style={{ color: 'var(--text-tertiary)' }}>
                          {' '}· {u.role}
                          {!u.is_anonymous && (u.email_verified ? ' · verified' : ' · not verified')}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Company Vault Facts */}
              <div>
                <h4 style={{ fontSize: 13, fontWeight: 700, marginBottom: 8, display: 'flex', alignItems: 'center', gap: 6 }}>
                  <Building2 size={14} color="#06b6d4" />
                  <span>Company Vault Facts ({selectedTenantDossier.vault_facts?.length || 0})</span>
                </h4>
                {!selectedTenantDossier.vault_facts?.length ? (
                  <p style={{ fontSize: 12, color: 'var(--text-tertiary)', margin: 0 }}>No vault facts extracted yet.</p>
                ) : (
                  <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 8, fontSize: 11.5 }}>
                    {selectedTenantDossier.vault_facts.map((fact) => (
                      <div key={fact.id} style={{ padding: '6px 10px', background: 'var(--bg-elevated)', borderRadius: 6 }}>
                        <span style={{ color: 'var(--text-tertiary)' }}>{fact.key}: </span>
                        <span style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{fact.value}</span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Tenders list */}
              <div>
                <h4 style={{ fontSize: 13, fontWeight: 700, marginBottom: 8, display: 'flex', alignItems: 'center', gap: 6 }}>
                  <FileText size={14} color="var(--accent-primary)" />
                  <span>Analyzed Tenders ({selectedTenantDossier.tenders?.length || 0})</span>
                </h4>
                {!selectedTenantDossier.tenders?.length ? (
                  <p style={{ fontSize: 12, color: 'var(--text-tertiary)', margin: 0 }}>No tenders uploaded yet.</p>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                    {selectedTenantDossier.tenders.map((tender) => (
                      <div
                        key={tender.id}
                        style={{
                          padding: '8px 12px',
                          background: 'var(--bg-elevated)',
                          borderRadius: 6,
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          fontSize: 12,
                        }}
                      >
                        <div>
                          <div style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{tender.title}</div>
                          {tender.ref_no && <div style={{ fontSize: 11, color: 'var(--text-tertiary)' }}>{tender.ref_no}</div>}
                        </div>
                        <span style={{ padding: '2px 8px', borderRadius: 999, background: 'var(--bg-surface)', fontSize: 11, fontWeight: 600 }}>
                          {tender.status}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Recent Credit Ledger Runs */}
              <div>
                <h4 style={{ fontSize: 13, fontWeight: 700, marginBottom: 8, display: 'flex', alignItems: 'center', gap: 6 }}>
                  <Activity size={14} color="#10b981" />
                  <span>Recent credit history ({selectedTenantDossier.ledger?.length || 0})</span>
                </h4>
                {!selectedTenantDossier.ledger?.length ? (
                  <p style={{ fontSize: 12, color: 'var(--text-tertiary)', margin: 0 }}>No ledger entries yet.</p>
                ) : (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 4, maxHeight: 180, overflowY: 'auto' }}>
                    {selectedTenantDossier.ledger.map((entry) => (
                      <div
                        key={entry.id}
                        style={{
                          padding: '6px 10px',
                          background: 'var(--bg-elevated)',
                          borderRadius: 6,
                          display: 'flex',
                          alignItems: 'center',
                          justifyContent: 'space-between',
                          fontSize: 11.5,
                          fontFamily: 'var(--font-mono)',
                        }}
                      >
                        <span title={entry.key || ''}>
                          {entry.operation_type}
                          {entry.reason && <span style={{ color: 'var(--text-tertiary)' }}> · {entry.reason}</span>}
                        </span>
                        <span style={{ color: entry.delta >= 0 ? '#10b981' : '#ef4444', fontWeight: 700 }}>
                          {entry.delta >= 0 ? `+${entry.delta}` : entry.delta} credits
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
