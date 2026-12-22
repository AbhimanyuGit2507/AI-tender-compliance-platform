import React, { useState } from 'react';
import { Search, RefreshCw, ChevronDown, ChevronUp, X } from 'lucide-react';

const LOG_PAGE_SIZE = 50;

export function AdminLogsTab({
  logSubTab,
  setLogSubTab,
  logSearch,
  setLogSearch,
  logsPage = 1,
  setLogsPage,
  logsTotal = 0,
  logsError = null,
  fetchLogs,
  logsLoading,
  auditLogs,
  emailLogs,
}) {
  const [expandedId, setExpandedId] = useState(null);
  const totalPages = Math.max(1, Math.ceil((logsTotal || 0) / LOG_PAGE_SIZE));
  const currentCount = logSubTab === 'audit' ? auditLogs.length : emailLogs.length;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 18 }}>
      {/* Sub-Tabs & Filter */}
      <div
        className="surface-card"
        style={{
          padding: '12px 18px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          gap: 16,
          flexWrap: 'wrap',
        }}
      >
        <div style={{ display: 'flex', gap: 6 }}>
          <button
            type="button"
            onClick={() => {
              setLogSubTab('audit');
              setLogsPage?.(1);
              setExpandedId(null);
            }}
            className={`btn ${logSubTab === 'audit' ? 'btn-primary' : 'btn-secondary'}`}
            style={{ fontSize: 12, padding: '6px 14px' }}
          >
            Platform Audit Trail
          </button>
          <button
            type="button"
            onClick={() => {
              setLogSubTab('email');
              setLogsPage?.(1);
              setExpandedId(null);
            }}
            className={`btn ${logSubTab === 'email' ? 'btn-primary' : 'btn-secondary'}`}
            style={{ fontSize: 12, padding: '6px 14px' }}
          >
            Brevo Email Logs
          </button>
        </div>

        <div style={{ display: 'flex', alignItems: 'center', gap: 8, flex: '1 1 260px', maxWidth: 420 }}>
          <Search size={14} color="var(--text-tertiary)" />
          <input
            type="text"
            placeholder={logSubTab === 'audit' ? 'Filter by action (e.g. admin.blog)...' : 'Filter by recipient email...'}
            value={logSearch}
            onChange={(e) => setLogSearch(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                setLogsPage?.(1);
                fetchLogs();
              }
            }}
            style={{
              width: '100%',
              background: 'transparent',
              border: 'none',
              outline: 'none',
              fontSize: 12.5,
              color: 'var(--text-primary)',
            }}
          />
          {logSearch && (
            <button
              type="button"
              onClick={() => {
                setLogSearch('');
                setLogsPage?.(1);
              }}
              aria-label="Clear log filter"
              style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text-tertiary)', padding: 2 }}
            >
              <X size={14} />
            </button>
          )}
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => {
              setLogsPage?.(1);
              fetchLogs();
            }}
            style={{ fontSize: 11.5, padding: '5px 10px' }}
          >
            Search
          </button>
        </div>
      </div>

      {logsError && (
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
          }}
        >
          <span>Could not load logs: {logsError}</span>
          <button type="button" className="btn btn-secondary" onClick={fetchLogs} style={{ fontSize: 12, padding: '5px 10px' }}>
            Retry
          </button>
        </div>
      )}

      {/* Logs Table */}
      <div className="surface-card" style={{ padding: 0, overflow: 'hidden' }}>
        <div style={{ overflowX: 'auto' }}>
          {logSubTab === 'audit' ? (
            <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', fontSize: 12 }}>
              <thead>
                <tr style={{ background: 'var(--bg-elevated)', borderBottom: '1px solid var(--border-subtle)', color: 'var(--text-secondary)' }}>
                  <th style={{ padding: '10px 14px', fontWeight: 600 }}>Timestamp</th>
                  <th style={{ padding: '10px 14px', fontWeight: 600 }}>Action</th>
                  <th style={{ padding: '10px 14px', fontWeight: 600 }}>Actor</th>
                  <th style={{ padding: '10px 14px', fontWeight: 600 }}>IP Address</th>
                  <th style={{ padding: '10px 14px', fontWeight: 600 }}>Event Details</th>
                </tr>
              </thead>
              <tbody>
                {logsLoading ? (
                  <tr>
                    <td colSpan={5} style={{ padding: 32, textAlign: 'center', color: 'var(--text-secondary)' }}>
                      <RefreshCw size={16} className="spin" style={{ margin: '0 auto 6px' }} />
                      <div>Loading audit entries...</div>
                    </td>
                  </tr>
                ) : auditLogs.length === 0 ? (
                  <tr>
                    <td colSpan={5} style={{ padding: 32, textAlign: 'center', color: 'var(--text-secondary)' }}>
                      No audit events recorded.
                    </td>
                  </tr>
                ) : (
                  auditLogs.map((log) => {
                    const detailsObj = log.details || log.details_jsonb;
                    const detailsStr = detailsObj ? JSON.stringify(detailsObj) : '';
                    const isExpanded = expandedId === log.id;
                    return (
                      <React.Fragment key={log.id}>
                        <tr style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                          <td style={{ padding: '10px 14px', fontFamily: 'var(--font-mono)', color: 'var(--text-tertiary)', whiteSpace: 'nowrap' }}>
                            {log.created_at ? new Date(log.created_at).toLocaleString('en-IN') : '—'}
                          </td>
                          <td style={{ padding: '10px 14px', fontWeight: 700, color: 'var(--text-primary)', fontFamily: 'var(--font-mono)' }}>
                            {log.action}
                          </td>
                          <td style={{ padding: '10px 14px', color: 'var(--text-secondary)' }}>
                            {log.user_email || log.user_id?.slice(0, 8) || 'System'}
                          </td>
                          <td style={{ padding: '10px 14px', fontFamily: 'var(--font-mono)', color: 'var(--text-tertiary)' }}>
                            {log.ip_address || '—'}
                          </td>
                          <td style={{ padding: '10px 14px', fontFamily: 'var(--font-mono)', fontSize: 11, color: 'var(--text-secondary)' }}>
                            {detailsStr ? (
                              <button
                                type="button"
                                onClick={() => setExpandedId(isExpanded ? null : log.id)}
                                style={{
                                  background: 'none',
                                  border: 'none',
                                  padding: 0,
                                  color: 'inherit',
                                  cursor: 'pointer',
                                  display: 'inline-flex',
                                  alignItems: 'center',
                                  gap: 6,
                                  fontFamily: 'inherit',
                                  fontSize: 'inherit',
                                  textAlign: 'left',
                                }}
                              >
                                <span>{detailsStr.length > 72 && !isExpanded ? `${detailsStr.slice(0, 72)}…` : detailsStr}</span>
                                {detailsStr.length > 72 && (isExpanded ? <ChevronUp size={13} /> : <ChevronDown size={13} />)}
                              </button>
                            ) : '—'}
                          </td>
                        </tr>
                        {isExpanded && detailsObj && (
                          <tr style={{ background: 'var(--bg-elevated)', borderBottom: '1px solid var(--border-subtle)' }}>
                            <td colSpan={5} style={{ padding: '10px 16px' }}>
                              <pre style={{ margin: 0, fontSize: 11, fontFamily: 'var(--font-mono)', whiteSpace: 'pre-wrap', wordBreak: 'break-word', color: 'var(--text-primary)' }}>
                                {JSON.stringify(detailsObj, null, 2)}
                              </pre>
                            </td>
                          </tr>
                        )}
                      </React.Fragment>
                    );
                  })
                )}
              </tbody>
            </table>
          ) : (
            <table style={{ width: '100%', borderCollapse: 'collapse', textAlign: 'left', fontSize: 12 }}>
              <thead>
                <tr style={{ background: 'var(--bg-elevated)', borderBottom: '1px solid var(--border-subtle)', color: 'var(--text-secondary)' }}>
                  <th style={{ padding: '10px 14px', fontWeight: 600 }}>Timestamp</th>
                  <th style={{ padding: '10px 14px', fontWeight: 600 }}>Recipient</th>
                  <th style={{ padding: '10px 14px', fontWeight: 600 }}>Template / Subject</th>
                  <th style={{ padding: '10px 14px', fontWeight: 600 }}>Status</th>
                  <th style={{ padding: '10px 14px', fontWeight: 600 }}>Message ID / Error</th>
                </tr>
              </thead>
              <tbody>
                {logsLoading ? (
                  <tr>
                    <td colSpan={5} style={{ padding: 32, textAlign: 'center', color: 'var(--text-secondary)' }}>
                      <RefreshCw size={16} className="spin" style={{ margin: '0 auto 6px' }} />
                      <div>Loading email delivery records...</div>
                    </td>
                  </tr>
                ) : emailLogs.length === 0 ? (
                  <tr>
                    <td colSpan={5} style={{ padding: 32, textAlign: 'center', color: 'var(--text-secondary)' }}>
                      No email delivery records found.
                    </td>
                  </tr>
                ) : (
                  emailLogs.map((log) => (
                    <tr key={log.id} style={{ borderBottom: '1px solid var(--border-subtle)' }}>
                      <td style={{ padding: '10px 14px', fontFamily: 'var(--font-mono)', color: 'var(--text-tertiary)', whiteSpace: 'nowrap' }}>
                        {log.created_at ? new Date(log.created_at).toLocaleString('en-IN') : '—'}
                      </td>
                      <td style={{ padding: '10px 14px', fontWeight: 600, color: 'var(--text-primary)' }}>
                        {log.recipient || log.recipient_email || '—'}
                      </td>
                      <td style={{ padding: '10px 14px', color: 'var(--text-secondary)' }}>
                        <div>{log.subject || log.template_type || 'Transactional Email'}</div>
                        {log.template_type && (
                          <div style={{ fontSize: 10.5, color: 'var(--text-tertiary)', fontFamily: 'var(--font-mono)' }}>{log.template_type}</div>
                        )}
                      </td>
                      <td style={{ padding: '10px 14px' }}>
                        <span
                          style={{
                            padding: '2px 8px',
                            borderRadius: 999,
                            fontSize: 10.5,
                            fontWeight: 700,
                            background: log.status === 'sent' ? 'rgba(16, 185, 129, 0.12)' : 'rgba(239, 68, 68, 0.12)',
                            color: log.status === 'sent' ? '#10b981' : '#ef4444',
                          }}
                        >
                          {log.status}
                        </span>
                      </td>
                      <td style={{ padding: '10px 14px', fontFamily: 'var(--font-mono)', fontSize: 11, color: log.error_message ? '#ef4444' : 'var(--text-tertiary)' }}>
                        {log.error_message || log.brevo_message_id || '—'}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          )}
        </div>

        {/* Pagination */}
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
          <span>Showing {currentCount} of {logsTotal} records</span>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <button
              type="button"
              disabled={logsPage <= 1}
              onClick={() => setLogsPage?.((p) => Math.max(1, p - 1))}
              className="btn btn-secondary"
              style={{ padding: '4px 10px', fontSize: 11 }}
            >
              Previous
            </button>
            <span style={{ fontFamily: 'var(--font-mono)' }}>Page {logsPage} of {totalPages}</span>
            <button
              type="button"
              disabled={logsPage >= totalPages}
              onClick={() => setLogsPage?.((p) => p + 1)}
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
