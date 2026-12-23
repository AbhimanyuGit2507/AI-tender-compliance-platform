import React, { useState, useEffect, useCallback } from 'react';
import { Send, MessageCircle, Mail, CheckCircle2, AlertTriangle, RefreshCw } from 'lucide-react';
import api from '../../services/api';

const SEGMENTS = [
  { id: 'newsletter', label: 'Newsletter Subscribers' },
  { id: 'all_users', label: 'All Marketing Opt-In Users' },
  { id: 'free_unused', label: 'Free Users (≥25 Unused Credits)' },
  { id: 'paying', label: 'Paying Customers' },
];

export function AdminCommsTab({ showToast, refreshToken = 0 }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [subject, setSubject] = useState('');
  const [body, setBody] = useState('');
  const [segment, setSegment] = useState('newsletter');
  const [sending, setSending] = useState(false);
  // One key per draft: pressing Send again after a failure resumes the same campaign instead of mailing people twice.
  const [draftKey, setDraftKey] = useState(() => crypto.randomUUID());
  const edit = (set) => (e) => { set(e.target.value); setDraftKey(crypto.randomUUID()); };

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.getAdminCommsOverview();
      setData(res);
    } catch (err) {
      setError(err?.message || 'Failed to load communications overview');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load, refreshToken]);

  const sendBroadcast = async (testOnly) => {
    if (subject.trim().length < 3 || body.trim().length < 5) {
      showToast?.('Enter both a subject and message body.', 'error');
      return;
    }
    if (!testOnly) {
      const count = data?.segments?.[segment] ?? 0;
      if (!window.confirm(`Send this email campaign to ${count} recipient(s) in "${segment}"?`)) return;
    }
    setSending(true);
    try {
      const res = await api.sendAdminBroadcast({
        subject: subject.trim(),
        body: body.trim(),
        segment,
        test_only: testOnly,
        ...(testOnly ? {} : { idempotency_key: draftKey }),
      });
      if (testOnly) {
        showToast?.(`Test email sent to ${res.recipient} (${res.status}).`);
      } else {
        showToast?.(`Broadcast sent: ${res.sent_count}/${res.total_recipients} delivered.`);
        setSubject('');
        setBody('');
        setDraftKey(crypto.randomUUID());
        await load();
      }
    } catch (err) {
      showToast?.(err?.message || 'Broadcast failed', 'error');
    } finally {
      setSending(false);
    }
  };

  if (loading && !data) {
    return <div className="surface-card" style={{ padding: 28 }}>Loading campaigns &amp; WhatsApp status…</div>;
  }
  if (error && !data) {
    return (
      <div className="surface-card" style={{ padding: 28, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
        <span style={{ color: '#ef4444' }}>{error}</span>
        <button type="button" className="btn btn-secondary" onClick={load}>
          <RefreshCw size={14} /> Retry
        </button>
      </div>
    );
  }

  const wa = data?.whatsapp || {};
  const isLive = wa.mode === 'live';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 20 }}>
      {/* WhatsApp Readiness Banner */}
      <div
        className="surface-card"
        style={{
          padding: 20,
          borderLeft: `4px solid ${isLive ? '#10b981' : '#f59e0b'}`,
          display: 'flex',
          flexWrap: 'wrap',
          justifyContent: 'space-between',
          gap: 12,
          alignItems: 'center',
        }}
      >
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <MessageCircle size={22} color={isLive ? '#10b981' : '#f59e0b'} />
          <div>
            <div style={{ fontWeight: 700, fontSize: 15, color: 'var(--text-primary)' }}>
              WhatsApp Business Adapter — {isLive ? `LIVE (${wa.provider})` : `DRY-RUN (${wa.provider || 'disabled'})`}
            </div>
            <div style={{ fontSize: 12.5, color: 'var(--text-secondary)', marginTop: 2 }}>
              {isLive
                ? 'Sending approved utility templates directly via configured provider.'
                : 'Ready for API keys! Messages are validated and logged to whatsapp_logs until WHATSAPP_PROVIDER is enabled.'}
              {wa.missing_env?.length > 0 ? ` Missing: ${wa.missing_env.join(', ')}.` : ''}
            </div>
          </div>
        </div>
        <span
          style={{
            fontSize: 11,
            fontWeight: 700,
            padding: '4px 10px',
            borderRadius: 999,
            background: isLive ? 'rgba(16,185,129,0.12)' : 'rgba(245,158,11,0.12)',
            color: isLive ? '#10b981' : '#d97706',
            display: 'inline-flex',
            alignItems: 'center',
            gap: 5,
          }}
        >
          {isLive ? <CheckCircle2 size={12} /> : <AlertTriangle size={12} />}
          {isLive ? 'LIVE' : 'DRY-RUN LOGGING'}
        </span>
      </div>

      {/* Broadcast Composer */}
      <div className="surface-card" style={{ padding: 24 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 16 }}>
          <Mail size={18} color="var(--accent-primary)" />
          <h3 style={{ margin: 0, fontSize: 16, fontWeight: 700 }}>Email Broadcast Composer</h3>
        </div>
        <div style={{ display: 'grid', gap: 12 }}>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: 12 }}>
            <label style={{ display: 'grid', gap: 6, fontSize: 12.5, fontWeight: 600 }}>
              Target Segment
              <select className="input" value={segment} onChange={edit(setSegment)}>
                {SEGMENTS.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.label} ({data?.segments?.[s.id] ?? 0})
                  </option>
                ))}
              </select>
            </label>
            <label style={{ display: 'grid', gap: 6, fontSize: 12.5, fontWeight: 600 }}>
              Email Subject
              <input
                className="input"
                value={subject}
                onChange={edit(setSubject)}
                placeholder="e.g. New CPWD Tender Alerts & Hindi Summary Mode"
                maxLength={255}
              />
            </label>
          </div>
          <label style={{ display: 'grid', gap: 6, fontSize: 12.5, fontWeight: 600 }}>
            Message Body (blank lines split paragraphs; branded shell &amp; one-click unsubscribe added automatically)
            <textarea
              className="input"
              rows={5}
              value={body}
              onChange={edit(setBody)}
              placeholder="Write your update or newsletter announcement…"
            />
          </label>
          <div style={{ display: 'flex', gap: 10, justifyContent: 'flex-end', flexWrap: 'wrap' }}>
            <button type="button" className="btn btn-secondary" disabled={sending} onClick={() => sendBroadcast(true)}>
              Send Test to Me
            </button>
            <button type="button" className="btn btn-primary" disabled={sending} onClick={() => sendBroadcast(false)}>
              <Send size={14} /> Send Broadcast ({data?.segments?.[segment] ?? 0})
            </button>
          </div>
        </div>
      </div>

      {/* Template Specs & Recent Campaigns */}
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(320px, 1fr))', gap: 20 }}>
        <div className="surface-card" style={{ padding: 20 }}>
          <h4 style={{ margin: '0 0 12px', fontSize: 14, fontWeight: 700 }}>WhatsApp Approved-Template Specs</h4>
          <div style={{ display: 'grid', gap: 10 }}>
            {(wa.templates || []).map((t) => (
              <div key={t.name} style={{ padding: 10, borderRadius: 8, background: 'var(--bg-elevated)', border: '1px solid var(--border-subtle)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12.5, fontWeight: 700 }}>
                  <code>{t.name}</code>
                  <span style={{ fontSize: 10.5, color: 'var(--text-secondary)' }}>{t.category}</span>
                </div>
                <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 4 }}>{t.body_preview}</div>
              </div>
            ))}
          </div>
        </div>

        <div className="surface-card" style={{ padding: 20 }}>
          <h4 style={{ margin: '0 0 12px', fontSize: 14, fontWeight: 700 }}>Recent Campaigns &amp; WhatsApp Logs</h4>
          <div style={{ display: 'grid', gap: 14 }}>
            <div>
              <div style={{ fontSize: 11.5, fontWeight: 700, color: 'var(--text-secondary)', marginBottom: 6 }}>EMAIL CAMPAIGNS</div>
              {(data?.campaigns || []).length === 0 ? (
                <div style={{ fontSize: 12.5, color: 'var(--text-secondary)' }}>No broadcast campaigns sent yet.</div>
              ) : (
                data.campaigns.map((c) => (
                  <div key={c.id} style={{ fontSize: 12.5, padding: '8px 0', borderBottom: '1px solid var(--border-subtle)' }}>
                    <strong>{c.subject}</strong> · {c.segment} · {c.sent_count}/{c.total_recipients} sent ({c.status})
                  </div>
                ))
              )}
            </div>
            <div>
              <div style={{ fontSize: 11.5, fontWeight: 700, color: 'var(--text-secondary)', marginBottom: 6 }}>WHATSAPP ACTIVITY</div>
              {(data?.whatsapp_logs || []).length === 0 ? (
                <div style={{ fontSize: 12.5, color: 'var(--text-secondary)' }}>No WhatsApp events recorded yet.</div>
              ) : (
                data.whatsapp_logs.slice(0, 10).map((w) => (
                  <div key={w.id} style={{ fontSize: 12, padding: '6px 0', borderBottom: '1px solid var(--border-subtle)' }}>
                    <code>{w.template_name}</code> → {w.recipient_phone} · <strong>{w.status}</strong> ({w.provider})
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

