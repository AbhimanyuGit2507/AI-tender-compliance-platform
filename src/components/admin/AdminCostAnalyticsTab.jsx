import React, { useCallback, useEffect, useState } from 'react';
import {
  ResponsiveContainer,
  ComposedChart,
  Area,
  Line,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from 'recharts';
import {
  TrendingDown,
  TrendingUp,
  Minus,
  ShieldCheck,
  RefreshCw,
  Cpu,
  Layers,
  AlertTriangle,
} from 'lucide-react';
import api from '../../services/api';

const RANGE_OPTIONS = [
  { id: 'day_30', label: 'Daily (30d)', granularity: 'day', days: 30 },
  { id: 'day_90', label: 'Daily (90d)', granularity: 'day', days: 90 },
  { id: 'month_365', label: 'Monthly (12m)', granularity: 'month', days: 365 },
  { id: 'year_all', label: 'Yearly (All)', granularity: 'year', days: 3650 },
];

const inr = (n, decimals = 2) =>
  `₹${Number(n || 0).toLocaleString('en-IN', { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}`;
const num = (n) => Number(n || 0).toLocaleString('en-IN');

export function AdminCostAnalyticsTab({ refreshToken = 0 }) {
  const [rangeId, setRangeId] = useState('day_30');
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const selected = RANGE_OPTIONS.find((r) => r.id === rangeId) || RANGE_OPTIONS[0];

  const load = useCallback(async () => {
    try {
      setLoading(true);
      const res = await api.getAdminCostAnalytics({
        granularity: selected.granularity,
        days: selected.days,
      });
      setData(res);
      setError(null);
    } catch (err) {
      setError(err.message || 'Could not load cost analytics');
    } finally {
      setLoading(false);
    }
  }, [selected.granularity, selected.days]);

  useEffect(() => {
    load();
  }, [load, refreshToken]);

  if (loading && !data) {
    return (
      <div className="surface-card" style={{ padding: 32, textAlign: 'center', fontSize: 13, color: 'var(--text-secondary)' }}>
        <RefreshCw size={18} className="spin" style={{ margin: '0 auto 8px' }} />
        <div>Loading live AI &amp; ITR cost analytics...</div>
      </div>
    );
  }

  if (error && !data) {
    return (
      <div className="surface-card" role="alert" style={{ padding: 24, color: '#ef4444', fontSize: 13, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <span>{error}</span>
        <button type="button" className="btn btn-secondary" onClick={load}>Retry</button>
      </div>
    );
  }

  const s = data?.summary || {};
  const policy = data?.policy || {};
  const series = data?.series || [];
  const byOp = data?.by_operation || [];
  const byModel = data?.by_model || [];
  const topTenders = data?.top_tenders || [];

  const TrendIcon =
    s.trend_direction === 'decreasing' ? TrendingDown
      : s.trend_direction === 'increasing' ? TrendingUp
        : Minus;
  const trendColor =
    s.trend_direction === 'decreasing' ? '#10b981'
      : s.trend_direction === 'increasing' ? '#ef4444'
        : 'var(--text-secondary)';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 22 }}>
      {/* Range selector + Governor badge */}
      <div className="surface-card" style={{ padding: '12px 16px', display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 12 }}>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          {RANGE_OPTIONS.map((opt) => (
            <button
              key={opt.id}
              type="button"
              onClick={() => setRangeId(opt.id)}
              className={`btn ${rangeId === opt.id ? 'btn-primary' : 'btn-secondary'}`}
              style={{ fontSize: 12, padding: '6px 12px' }}
            >
              {opt.label}
            </button>
          ))}
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, fontSize: 12, color: policy.enabled ? '#10b981' : 'var(--text-secondary)' }}>
          <ShieldCheck size={15} />
          <span>
            Dynamic Cost Governor: <strong>{policy.enabled ? 'ACTIVE' : 'OFF'}</strong>{' '}
            (Soft {inr(policy.soft_budget_inr, 0)} · Hard {inr(policy.hard_budget_inr, 0)} · OCR econ p.{policy.ocr_economy_after_page})
          </span>
        </div>
      </div>

      {/* KPI Row */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 14 }}>
        <div className="surface-card" style={{ padding: 18 }}>
          <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', marginBottom: 8 }}>Total Variable Cost</div>
          <div style={{ fontSize: 24, fontWeight: 900, fontFamily: 'var(--font-mono)' }}>{inr(s.total_cost_inr)}</div>
          <div style={{ fontSize: 11.5, color: 'var(--text-tertiary)', marginTop: 4 }}>
            AI {inr(s.ai_cost_inr)} · ITR {inr(s.itr_cost_inr)}
          </div>
        </div>

        <div className="surface-card" style={{ padding: 18 }}>
          <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', marginBottom: 8 }}>Avg Cost / Tender</div>
          <div style={{ fontSize: 24, fontWeight: 900, fontFamily: 'var(--font-mono)' }}>{inr(s.avg_cost_per_tender)}</div>
          <div style={{ fontSize: 11.5, color: trendColor, marginTop: 4, display: 'flex', alignItems: 'center', gap: 4, fontWeight: 700 }}>
            <TrendIcon size={13} />
            <span>
              {s.trend_pct > 0 ? `+${s.trend_pct}%` : `${s.trend_pct || 0}%`} vs prev period ({num(s.tenders_counted)} tenders)
            </span>
          </div>
        </div>

        <div className="surface-card" style={{ padding: 18 }}>
          <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', marginBottom: 8 }}>Real Gross Margin</div>
          <div style={{ fontSize: 24, fontWeight: 900, fontFamily: 'var(--font-mono)', color: s.gross_margin_pct == null ? 'var(--text-primary)' : s.gross_margin_pct >= 70 ? '#10b981' : '#f59e0b' }}>
            {s.gross_margin_pct == null ? '—' : `${s.gross_margin_pct}%`}
          </div>
          <div style={{ fontSize: 11.5, color: 'var(--text-tertiary)', marginTop: 4 }}>
            Revenue {inr(s.revenue_inr, 0)} (net of 2.36% RZP)
          </div>
        </div>

        <div className="surface-card" style={{ padding: 18 }}>
          <div style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-secondary)', marginBottom: 8 }}>Dynamic Governor Savings</div>
          <div style={{ fontSize: 24, fontWeight: 900, fontFamily: 'var(--font-mono)', color: '#10b981' }}>{inr(s.saved_inr)}</div>
          <div style={{ fontSize: 11.5, color: 'var(--text-tertiary)', marginTop: 4 }}>
            {num(s.downgraded_calls)} edge-case calls auto-tuned
          </div>
        </div>
      </div>

      {/* Charts Grid */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(360px, 1fr))', gap: 18 }}>
        <div className="surface-card" style={{ padding: 20 }}>
          <h3 style={{ fontSize: 14.5, fontWeight: 800, margin: '0 0 4px' }}>Cost Trend ({selected.label})</h3>
          <p style={{ fontSize: 12, color: 'var(--text-secondary)', margin: '0 0 16px' }}>
            Total variable spend (AI + ITR) vs average cost per tender.
          </p>
          {series.length === 0 ? (
            <div style={{ padding: 36, textAlign: 'center', fontSize: 13, color: 'var(--text-tertiary)' }}>
              No billed calls recorded in this window yet. Live calls automatically appear here.
            </div>
          ) : (
            <ResponsiveContainer width="100%" height={260}>
              <ComposedChart data={series}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.2)" />
                <XAxis dataKey="label" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip formatter={(v) => inr(v)} />
                <Area type="monotone" dataKey="total_cost_inr" name="Total Spend" fill="rgba(1,61,141,0.18)" stroke="#013D8D" strokeWidth={2} />
                <Line type="monotone" dataKey="avg_cost_per_tender" name="Avg / Tender" stroke="#EC4F01" strokeWidth={2} dot={{ r: 3 }} />
              </ComposedChart>
            </ResponsiveContainer>
          )}
        </div>

        <div className="surface-card" style={{ padding: 20 }}>
          <h3 style={{ fontSize: 14.5, fontWeight: 800, margin: '0 0 4px', display: 'flex', alignItems: 'center', gap: 6 }}>
            <Layers size={15} color="var(--accent-primary)" /> Spend by Stage / Operation
          </h3>
          <p style={{ fontSize: 12, color: 'var(--text-secondary)', margin: '0 0 16px' }}>
            Shows exactly which workflow step drives cost.
          </p>
          {byOp.length === 0 ? (
            <div style={{ padding: 36, textAlign: 'center', fontSize: 13, color: 'var(--text-tertiary)' }}>
              No operation breakdown yet.
            </div>
          ) : (
            <ResponsiveContainer width="100%" height={260}>
              <BarChart data={byOp}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(148,163,184,0.2)" />
                <XAxis dataKey="operation_type" tick={{ fontSize: 10 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip formatter={(v) => inr(v, 4)} />
                <Bar dataKey="cost_inr" name="Cost (INR)" fill="#00A9F3" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          )}
        </div>
      </div>

      {/* Model Breakdown Table */}
      <div className="surface-card" style={{ padding: 0, overflow: 'hidden' }}>
        <div style={{ padding: '16px 20px', borderBottom: '1px solid var(--border-subtle)' }}>
          <h3 style={{ fontSize: 14.5, fontWeight: 800, margin: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
            <Cpu size={15} color="var(--accent-primary)" /> Model &amp; Provider Breakdown
          </h3>
        </div>
        {byModel.length === 0 ? (
          <div style={{ padding: 24, fontSize: 13, color: 'var(--text-secondary)' }}>No model calls recorded yet.</div>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12, textAlign: 'left' }}>
              <thead>
                <tr style={{ background: 'var(--bg-elevated)', borderBottom: '1px solid var(--border-subtle)', color: 'var(--text-secondary)' }}>
                  <th style={{ padding: '10px 14px' }}>Model</th>
                  <th style={{ padding: '10px 14px' }}>Provider</th>
                  <th style={{ padding: '10px 14px' }}>Calls</th>
                  <th style={{ padding: '10px 14px' }}>Tokens (In / Out)</th>
                  <th style={{ padding: '10px 14px' }}>Avg Latency</th>
                  <th style={{ padding: '10px 14px' }}>Auto-Tuned</th>
                  <th style={{ padding: '10px 14px', textAlign: 'right' }}>Total Cost</th>
                </tr>
              </thead>
              <tbody>
                {byModel.map((m) => (
                  <tr key={`${m.provider}:${m.model_id}`} style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                    <td style={{ padding: '10px 14px', fontFamily: 'var(--font-mono)', fontWeight: 700 }}>{m.model_id}</td>
                    <td style={{ padding: '10px 14px', color: 'var(--text-secondary)' }}>{m.provider}</td>
                    <td style={{ padding: '10px 14px', fontFamily: 'var(--font-mono)' }}>{num(m.calls)}</td>
                    <td style={{ padding: '10px 14px', fontFamily: 'var(--font-mono)', color: 'var(--text-secondary)' }}>
                      {num(m.input_tokens)} / {num(m.output_tokens)}
                    </td>
                    <td style={{ padding: '10px 14px', fontFamily: 'var(--font-mono)' }}>{m.avg_latency_ms} ms</td>
                    <td style={{ padding: '10px 14px', fontFamily: 'var(--font-mono)', color: m.downgraded_calls > 0 ? '#f59e0b' : 'var(--text-tertiary)' }}>
                      {num(m.downgraded_calls)}
                    </td>
                    <td style={{ padding: '10px 14px', textAlign: 'right', fontFamily: 'var(--font-mono)', fontWeight: 700 }}>{inr(m.cost_inr, 4)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Top Expensive Tenders */}
      <div className="surface-card" style={{ padding: 0, overflow: 'hidden' }}>
        <div style={{ padding: '16px 20px', borderBottom: '1px solid var(--border-subtle)' }}>
          <h3 style={{ fontSize: 14.5, fontWeight: 800, margin: 0, display: 'flex', alignItems: 'center', gap: 8 }}>
            <AlertTriangle size={15} color="#EC4F01" /> Most Expensive Tenders (vs {inr(policy.hard_budget_inr, 0)} Hard Cap)
          </h3>
        </div>
        {topTenders.length === 0 ? (
          <div style={{ padding: 24, fontSize: 13, color: 'var(--text-secondary)' }}>No per-tender cost records yet.</div>
        ) : (
          <div style={{ overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 12, textAlign: 'left' }}>
              <thead>
                <tr style={{ background: 'var(--bg-elevated)', borderBottom: '1px solid var(--border-subtle)', color: 'var(--text-secondary)' }}>
                  <th style={{ padding: '10px 14px' }}>Tender</th>
                  <th style={{ padding: '10px 14px' }}>Calls</th>
                  <th style={{ padding: '10px 14px' }}>Auto-Tuned</th>
                  <th style={{ padding: '10px 14px' }}>Budget Used</th>
                  <th style={{ padding: '10px 14px', textAlign: 'right' }}>Saved</th>
                  <th style={{ padding: '10px 14px', textAlign: 'right' }}>Cost</th>
                </tr>
              </thead>
              <tbody>
                {topTenders.map((t) => {
                  const pct = Math.min(100, t.budget_pct || 0);
                  const barColor = pct >= 90 ? '#ef4444' : pct >= 45 ? '#f59e0b' : '#10b981';
                  return (
                    <tr key={t.tender_id} style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                      <td style={{ padding: '10px 14px', maxWidth: 320 }}>
                        <div style={{ fontWeight: 700, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{t.title}</div>
                        <div style={{ fontSize: 10.5, fontFamily: 'var(--font-mono)', color: 'var(--text-tertiary)' }}>{t.tender_id.slice(0, 8)}...</div>
                      </td>
                      <td style={{ padding: '10px 14px', fontFamily: 'var(--font-mono)' }}>{num(t.calls)}</td>
                      <td style={{ padding: '10px 14px', fontFamily: 'var(--font-mono)' }}>{num(t.downgraded_calls)}</td>
                      <td style={{ padding: '10px 14px', minWidth: 130 }}>
                        <div style={{ fontSize: 10.5, fontFamily: 'var(--font-mono)', marginBottom: 4 }}>{t.budget_pct}%</div>
                        <div style={{ height: 6, borderRadius: 999, background: 'var(--bg-elevated)', overflow: 'hidden' }}>
                          <div style={{ width: `${pct}%`, height: '100%', background: barColor }} />
                        </div>
                      </td>
                      <td style={{ padding: '10px 14px', textAlign: 'right', fontFamily: 'var(--font-mono)', color: '#10b981' }}>{inr(t.saved_inr)}</td>
                      <td style={{ padding: '10px 14px', textAlign: 'right', fontFamily: 'var(--font-mono)', fontWeight: 700 }}>{inr(t.cost_inr)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}

