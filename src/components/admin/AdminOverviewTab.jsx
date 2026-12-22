import React from 'react';
import { TrendingUp, BookOpen, AlertTriangle, Mail } from 'lucide-react';

const inr = (n) => `₹${Number(n || 0).toLocaleString('en-IN')}`;
const num = (n) => Number(n || 0).toLocaleString('en-IN');

function Kpi({ label, value, note, onClick, accent }) {
  return (
    <div
      className="surface-card"
      onClick={onClick}
      role={onClick ? 'button' : undefined}
      tabIndex={onClick ? 0 : undefined}
      onKeyDown={onClick ? (e) => (e.key === 'Enter' || e.key === ' ') && onClick() : undefined}
      style={{
        padding: 20,
        cursor: onClick ? 'pointer' : 'default',
        transition: 'border-color 140ms ease',
      }}
    >
      <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', marginBottom: 12 }}>{label}</div>
      <div style={{ fontSize: 26, fontWeight: 900, fontFamily: 'var(--font-mono)', color: accent || 'var(--text-primary)', marginBottom: 6 }}>
        {value}
      </div>
      <div style={{ fontSize: 12, color: 'var(--text-tertiary)' }}>{note}</div>
    </div>
  );
}

export function AdminOverviewTab({ metrics, loading = false, error = null, onRetry, onNavigateTab }) {
  if (loading && !metrics) {
    return (
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 16 }}>
        {[1, 2, 3, 4].map((i) => (
          <div key={i} className="surface-card" style={{ padding: 20, height: 112, opacity: 0.6 }} />
        ))}
      </div>
    );
  }
  if (error || !metrics) {
    return (
      <div className="surface-card" role="alert" style={{ padding: 24 }}>
        <h3 style={{ fontSize: 15, fontWeight: 800, marginBottom: 6 }}>Metrics could not be loaded</h3>
        <p style={{ fontSize: 13, color: 'var(--text-secondary)', marginBottom: 12 }}>
          {error ? String(error) : 'No data yet.'} The numbers are not shown, so nothing here is a guess.
        </p>
        {onRetry && (
          <button type="button" className="btn btn-secondary" onClick={onRetry}>
            Try again
          </button>
        )}
      </div>
    );
  }

  const stages = metrics.stage_counts || {};
  const reads = Math.max(stages.read || 0, 1);
  const failedJobs = Number(metrics.failed_jobs || 0);
  const funnel = [
    { stage: 'Read the tender', count: stages.read || 0, color: '#00A9F3' },
    { stage: 'Eligibility check', count: stages.eligibility || 0, color: 'var(--accent-primary)' },
    { stage: 'Bid file', count: stages.bid_file || 0, color: '#10b981' },
  ];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 22 }}>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: 16 }}>
        <Kpi
          label="Revenue (all time)"
          value={inr(metrics.revenue_inr_incl_gst)}
          note={`${num(metrics.paid_orders)} paid orders · avg ${inr(metrics.avg_order_value_inr)}`}
        />
        <Kpi
          label="Revenue (30 days)"
          value={inr(metrics.revenue_30d_inr_incl_gst)}
          note="Paid Razorpay orders; demo orders excluded"
        />
        <Kpi
          label="Customers"
          value={num(metrics.tenants_active)}
          note={`${num(metrics.paying_tenants)} paying · ${num(metrics.tenants_total)} total (guests excluded)`}
          onClick={onNavigateTab ? () => onNavigateTab('customers') : undefined}
        />
        <Kpi
          label="Credits held by customers"
          value={`${num(metrics.credits_liability)} credits`}
          note={`Minted ${num(metrics.credits_minted)} · used ${num(metrics.credits_burned_net)} (net of refunds)`}
        />
      </div>

      {/* Quick Ops & Content Strip */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 14 }}>
        <div
          className="surface-card"
          onClick={() => onNavigateTab?.('ops')}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onNavigateTab?.('ops')}
          style={{ padding: '14px 18px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', cursor: 'pointer' }}
        >
          <div>
            <div style={{ fontSize: 11.5, color: 'var(--text-secondary)', fontWeight: 600 }}>Failed background jobs</div>
            <div style={{ fontSize: 20, fontWeight: 800, fontFamily: 'var(--font-mono)', color: failedJobs > 0 ? '#ef4444' : '#10b981' }}>
              {num(failedJobs)}
            </div>
          </div>
          <AlertTriangle size={18} color={failedJobs > 0 ? '#ef4444' : '#10b981'} />
        </div>

        <div
          className="surface-card"
          onClick={() => onNavigateTab?.('blogs')}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onNavigateTab?.('blogs')}
          style={{ padding: '14px 18px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', cursor: 'pointer' }}
        >
          <div>
            <div style={{ fontSize: 11.5, color: 'var(--text-secondary)', fontWeight: 600 }}>Blog articles</div>
            <div style={{ fontSize: 20, fontWeight: 800, fontFamily: 'var(--font-mono)' }}>
              {num(metrics.blog_published || 0)}{' '}
              <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-tertiary)' }}>
                live · {num(metrics.blog_draft || 0)} draft
              </span>
            </div>
          </div>
          <BookOpen size={18} color="var(--accent-primary)" />
        </div>

        <div
          className="surface-card"
          onClick={() => onNavigateTab?.('ops')}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onNavigateTab?.('ops')}
          style={{ padding: '14px 18px', display: 'flex', alignItems: 'center', justifyContent: 'space-between', cursor: 'pointer' }}
        >
          <div>
            <div style={{ fontSize: 11.5, color: 'var(--text-secondary)', fontWeight: 600 }}>Newsletter subscribers</div>
            <div style={{ fontSize: 20, fontWeight: 800, fontFamily: 'var(--font-mono)' }}>
              {num(metrics.newsletter_active || 0)}
            </div>
          </div>
          <Mail size={18} color="var(--accent-primary)" />
        </div>
      </div>

      <div className="surface-card" style={{ padding: 24 }}>
        <h3 style={{ fontSize: 15, fontWeight: 800, marginBottom: 6, display: 'flex', alignItems: 'center', gap: 8 }}>
          <TrendingUp size={16} color="var(--accent-primary)" />
          <span>Paid stages funnel</span>
        </h3>
        <p style={{ fontSize: 12, color: 'var(--text-secondary)', marginBottom: 20 }}>
          Tenders with a paid (or free daily) stage in the credit ledger. Refunded stages are not counted.
          {` ${num(metrics.tenders_total)} tenders uploaded in all.`}
        </p>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
          {funnel.map((item) => {
            const percent = stages.read ? Math.min(100, Math.round((item.count / reads) * 100)) : 0;
            return (
              <div key={item.stage} style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12 }}>
                  <span style={{ fontWeight: 600, color: 'var(--text-primary)' }}>{item.stage}</span>
                  <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 700, color: item.color }}>
                    {num(item.count)} tenders ({percent}%)
                  </span>
                </div>
                <div style={{ width: '100%', height: 8, background: 'var(--bg-elevated)', borderRadius: 999, overflow: 'hidden' }}>
                  <div style={{ width: `${Math.min(percent, 100)}%`, height: '100%', background: item.color, borderRadius: 999 }} />
                </div>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
