import React, { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Cpu,
  HardDrive,
  RefreshCw,
  Scale,
  Users,
} from 'lucide-react';
import api from '../../services/api';

function fmtAge(seconds) {
  if (seconds == null) return '—';
  if (seconds < 60) return `${seconds}s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${seconds % 60}s`;
  return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
}

function fmtTime(iso) {
  if (!iso) return '—';
  try {
    return new Date(iso).toLocaleString('en-IN');
  } catch {
    return iso;
  }
}

export function AdminOpsTab({ showToast, refreshToken = 0 }) {
  const [ops, setOps] = useState(null);
  const [recon, setRecon] = useState(null);
  const [newsletter, setNewsletter] = useState({ items: [], total: 0 });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [runningRecon, setRunningRecon] = useState(false);

  const load = useCallback(async () => {
    try {
      setLoading(true);
      const [opsRes, reconRes, newsRes] = await Promise.allSettled([
        api.getAdminOps(),
        api.getAdminLedgerReconciliation(),
        api.getAdminNewsletter({ activeOnly: false, limit: 25 }),
      ]);
      if (opsRes.status === 'fulfilled') setOps(opsRes.value);
      if (reconRes.status === 'fulfilled') setRecon(reconRes.value?.last_run || null);
      if (newsRes.status === 'fulfilled') setNewsletter(newsRes.value || { items: [], total: 0 });

      const firstErr = [opsRes, reconRes].find((r) => r.status === 'rejected');
      setError(firstErr ? (firstErr.reason?.message || 'Failed to load ops data') : null);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load, refreshToken]);

  const triggerRecon = async () => {
    try {
      setRunningRecon(true);
      const res = await api.runAdminLedgerReconciliation();
      showToast?.(`Reconciliation job queued (${String(res?.job_id || '').slice(0, 8)}). Refresh shortly to view results.`);
    } catch (err) {
      showToast?.(err.message || 'Could not queue reconciliation', 'error');
    } finally {
      setRunningRecon(false);
    }
  };

  if (loading && !ops) {
    return (
      <div className="surface-card" style={{ padding: 28, textAlign: 'center', color: 'var(--text-secondary)', fontSize: 13 }}>
        <RefreshCw size={18} className="spin" style={{ margin: '0 auto 8px' }} />
        <div>Loading live operations &amp; ledger health...</div>
      </div>
    );
  }

  const jobs = ops?.jobs || {};
  const failures = ops?.recent_failures || [];
  const mismatchCount = recon?.mismatches ?? 0;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 22 }}>
      {error && (
        <div
          className="surface-card"
          role="alert"
          style={{
            padding: '12px 16px',
            borderColor: 'rgba(239, 68, 68, 0.35)',
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 12,
            fontSize: 13,
            color: '#ef4444',
          }}
        >
          <span>Partial ops data failed to load: {error}</span>
          <button type="button" className="btn btn-secondary" onClick={load} style={{ fontSize: 12, padding: '5px 10px' }}>
            Retry
          </button>
        </div>
      )}

      {/* Runtime & Queue Health KPIs */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 14 }}>
        <div className="surface-card" style={{ padding: 18 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--text-secondary)', fontWeight: 600, marginBottom: 8 }}>
            <Cpu size={14} color="var(--accent-primary)" /> Process Memory
          </div>
          <div style={{ fontSize: 24, fontWeight: 900, fontFamily: 'var(--font-mono)' }}>
            {ops ? `${ops.rss_mb} MB` : '—'}
          </div>
          <div style={{ fontSize: 11.5, color: 'var(--text-tertiary)', marginTop: 4 }}>
            Concurrency: {ops?.ingest_concurrency ?? '—'}
          </div>
        </div>

        <div className="surface-card" style={{ padding: 18 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--text-secondary)', fontWeight: 600, marginBottom: 8 }}>
            <HardDrive size={14} color="var(--accent-primary)" /> Storage Backend
          </div>
          <div style={{ fontSize: 22, fontWeight: 900, fontFamily: 'var(--font-mono)', textTransform: 'uppercase' }}>
            {ops?.storage_backend || '—'}
          </div>
          <div style={{ fontSize: 11.5, color: 'var(--text-tertiary)', marginTop: 4 }}>
            Completed jobs: {jobs.done ?? 0}
          </div>
        </div>

        <div className="surface-card" style={{ padding: 18 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--text-secondary)', fontWeight: 600, marginBottom: 8 }}>
            <Activity size={14} color="var(--accent-primary)" /> Active Queue
          </div>
          <div style={{ fontSize: 24, fontWeight: 900, fontFamily: 'var(--font-mono)' }}>
            {(jobs.queued ?? 0) + (jobs.running ?? 0)}
          </div>
          <div style={{ fontSize: 11.5, color: 'var(--text-tertiary)', marginTop: 4 }}>
            Queued: {jobs.queued ?? 0} ({fmtAge(ops?.oldest_queued_seconds)}) · Running: {jobs.running ?? 0} ({fmtAge(ops?.oldest_running_seconds)})
          </div>
        </div>

        <div className="surface-card" style={{ padding: 18 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12, color: 'var(--text-secondary)', fontWeight: 600, marginBottom: 8 }}>
            <AlertTriangle size={14} color={(jobs.failed ?? 0) > 0 ? '#ef4444' : '#10b981'} /> Failed Jobs
          </div>
          <div style={{ fontSize: 24, fontWeight: 900, fontFamily: 'var(--font-mono)', color: (jobs.failed ?? 0) > 0 ? '#ef4444' : '#10b981' }}>
            {jobs.failed ?? 0}
          </div>
          <div style={{ fontSize: 11.5, color: 'var(--text-tertiary)', marginTop: 4 }}>
            Showing latest {failures.length} below
          </div>
        </div>
      </div>

      {/* Wallet vs Ledger Reconciliation */}
      <div className="surface-card" style={{ padding: 22 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12, marginBottom: 14 }}>
          <div>
            <h3 style={{ fontSize: 15, fontWeight: 800, display: 'flex', alignItems: 'center', gap: 8, margin: 0 }}>
              <Scale size={16} color="var(--accent-primary)" />
              <span>Wallet vs. Ledger Reconciliation</span>
            </h3>
            <p style={{ fontSize: 12, color: 'var(--text-secondary)', margin: '4px 0 0' }}>
              Verifies that every tenant&apos;s stored credit balance equals the exact sum of its immutable ledger rows.
            </p>
          </div>
          <button
            type="button"
            className="btn btn-primary"
            onClick={triggerRecon}
            disabled={runningRecon}
            style={{ fontSize: 12, display: 'inline-flex', alignItems: 'center', gap: 6 }}
          >
            <RefreshCw size={13} className={runningRecon ? 'spin' : ''} />
            <span>{runningRecon ? 'Queuing...' : 'Run Reconciliation Now'}</span>
          </button>
        </div>

        {!recon ? (
          <div style={{ padding: 14, background: 'var(--bg-elevated)', borderRadius: 8, fontSize: 12.5, color: 'var(--text-secondary)' }}>
            No reconciliation run has completed yet. Click <strong>Run Reconciliation Now</strong> to queue one.
          </div>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div style={{ display: 'flex', flexWrap: 'wrap', gap: 18, padding: 14, background: 'var(--bg-elevated)', borderRadius: 10, fontSize: 12.5 }}>
              <div>
                <span style={{ color: 'var(--text-tertiary)' }}>Last finished: </span>
                <strong>{fmtTime(recon.finished_at)}</strong>
              </div>
              <div>
                <span style={{ color: 'var(--text-tertiary)' }}>Tenants checked: </span>
                <strong style={{ fontFamily: 'var(--font-mono)' }}>{recon.tenants_checked}</strong>
              </div>
              <div style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
                {mismatchCount === 0
                  ? <CheckCircle2 size={14} color="#10b981" />
                  : <AlertTriangle size={14} color="#ef4444" />}
                <span style={{ color: mismatchCount === 0 ? '#10b981' : '#ef4444', fontWeight: 700 }}>
                  {mismatchCount} mismatches
                </span>
              </div>
              <div>
                <span style={{ color: 'var(--text-tertiary)' }}>Orphan rows: </span>
                <strong style={{ fontFamily: 'var(--font-mono)' }}>{recon.orphan_rows ?? 0}</strong>
              </div>
            </div>

            {Array.isArray(recon.details) && recon.details.length > 0 && (
              <div style={{ overflowX: 'auto' }}>
                <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12, textAlign: 'left' }}>
                  <thead>
                    <tr style={{ borderBottom: '1px solid var(--border-subtle)', color: 'var(--text-secondary)' }}>
                      <th style={{ padding: '8px 10px' }}>Tenant ID</th>
                      <th style={{ padding: '8px 10px' }}>Wallet</th>
                      <th style={{ padding: '8px 10px' }}>Ledger Sum</th>
                      <th style={{ padding: '8px 10px' }}>Diff</th>
                    </tr>
                  </thead>
                  <tbody>
                    {recon.details.map((d, idx) => (
                      <tr key={d.tenant_id || idx} style={{ borderBottom: '1px solid var(--border-subtle)', fontFamily: 'var(--font-mono)' }}>
                        <td style={{ padding: '8px 10px' }}>{d.tenant_id}</td>
                        <td style={{ padding: '8px 10px' }}>{d.balance ?? '—'}</td>
                        <td style={{ padding: '8px 10px' }}>{d.ledger_sum ?? '—'}</td>
                        <td style={{ padding: '8px 10px', color: '#ef4444', fontWeight: 700 }}>{d.diff ?? '—'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Recent Failed Jobs */}
      <div className="surface-card" style={{ padding: 0, overflow: 'hidden' }}>
        <div style={{ padding: '16px 20px', borderBottom: '1px solid var(--border-subtle)' }}>
          <h3 style={{ fontSize: 15, fontWeight: 800, margin: 0 }}>Recent Failed Jobs ({failures.length})</h3>
        </div>
        {failures.length === 0 ? (
          <div style={{ padding: 24, fontSize: 13, color: '#10b981', display: 'flex', alignItems: 'center', gap: 8 }}>
            <CheckCircle2 size={16} /> No failed background jobs recorded.
          </div>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12, textAlign: 'left' }}>
              <thead>
                <tr style={{ background: 'var(--bg-elevated)', borderBottom: '1px solid var(--border-subtle)', color: 'var(--text-secondary)' }}>
                  <th style={{ padding: '10px 14px' }}>When</th>
                  <th style={{ padding: '10px 14px' }}>Kind</th>
                  <th style={{ padding: '10px 14px' }}>Attempts</th>
                  <th style={{ padding: '10px 14px' }}>Last Error</th>
                </tr>
              </thead>
              <tbody>
                {failures.map((f) => (
                  <tr key={f.job_id} style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                    <td style={{ padding: '10px 14px', fontFamily: 'var(--font-mono)', whiteSpace: 'nowrap', color: 'var(--text-tertiary)' }}>
                      {fmtTime(f.at)}
                    </td>
                    <td style={{ padding: '10px 14px', fontFamily: 'var(--font-mono)', fontWeight: 700 }}>{f.kind}</td>
                    <td style={{ padding: '10px 14px', fontFamily: 'var(--font-mono)' }}>{f.attempts}</td>
                    <td style={{ padding: '10px 14px', color: '#ef4444', fontFamily: 'var(--font-mono)', fontSize: 11.5 }}>
                      {f.last_error || '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Newsletter Subscribers Snapshot */}
      <div className="surface-card" style={{ padding: 0, overflow: 'hidden' }}>
        <div style={{ padding: '16px 20px', borderBottom: '1px solid var(--border-subtle)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <h3 style={{ fontSize: 15, fontWeight: 800, margin: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
            <Users size={15} color="var(--accent-primary)" />
            <span>Newsletter Subscribers ({newsletter.total})</span>
          </h3>
        </div>
        {newsletter.items.length === 0 ? (
          <div style={{ padding: 24, fontSize: 13, color: 'var(--text-secondary)' }}>No newsletter subscribers yet.</div>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12, textAlign: 'left' }}>
              <thead>
                <tr style={{ background: 'var(--bg-elevated)', borderBottom: '1px solid var(--border-subtle)', color: 'var(--text-secondary)' }}>
                  <th style={{ padding: '10px 14px' }}>Email</th>
                  <th style={{ padding: '10px 14px' }}>Name / Company</th>
                  <th style={{ padding: '10px 14px' }}>Source</th>
                  <th style={{ padding: '10px 14px' }}>Status</th>
                  <th style={{ padding: '10px 14px' }}>Joined</th>
                </tr>
              </thead>
              <tbody>
                {newsletter.items.map((s) => (
                  <tr key={s.id} style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                    <td style={{ padding: '10px 14px', fontWeight: 600 }}>{s.email}</td>
                    <td style={{ padding: '10px 14px', color: 'var(--text-secondary)' }}>
                      {[s.name, s.company].filter(Boolean).join(' · ') || '—'}
                    </td>
                    <td style={{ padding: '10px 14px', color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)' }}>{s.opt_in_source}</td>
                    <td style={{ padding: '10px 14px' }}>
                      <span
                        style={{
                          padding: '2px 8px',
                          borderRadius: 999,
                          fontSize: 10.5,
                          fontWeight: 700,
                          background: s.is_active ? 'rgba(16, 185, 129, 0.12)' : 'rgba(148, 163, 184, 0.16)',
                          color: s.is_active ? '#10b981' : 'var(--text-secondary)',
                        }}
                      >
                        {s.is_active ? 'Active' : 'Unsubscribed'}
                      </span>
                    </td>
                    <td style={{ padding: '10px 14px', color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)', whiteSpace: 'nowrap' }}>
                      {fmtTime(s.created_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

