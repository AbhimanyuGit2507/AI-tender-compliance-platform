import React from 'react';
import {
  FileText,
  Calendar,
  MapPin,
  Building2,
  IndianRupee,
  ShieldCheck,
  Clock,
  AlertTriangle,
  CheckCircle2,
  ArrowRight,
  Layers,
  Receipt,
  Scale,
} from 'lucide-react';

export function TenderSummaryTab({ currentTender, onProceedToEligibility }) {
  if (!currentTender) return null;

  const summary = currentTender.summary || {};
  const isProcessing = currentTender.status === 'processing' || currentTender.verdict === 'Processing';
  const isFailed = currentTender.status === 'FAILED' || currentTender.status === 'error' || currentTender.verdict === 'Failed';

  const estValCr = currentTender.estimatedValueCr || 0;
  const emdLakhs = currentTender.emdLakhs || 0;
  const feeDisplay =
    summary.tender_fee_display ||
    (summary.tender_fee_inr === 0
      ? 'NIL / Exempt'
      : summary.tender_fee_inr
      ? `₹${Number(summary.tender_fee_inr).toLocaleString('en-IN')}`
      : 'As per NIT');

  const detailedScope =
    summary.detailed_scope ||
    summary.summary ||
    (isProcessing
      ? 'Tender parsing is currently running on the server. Scope of work and commercial parameters will appear automatically once extraction finishes.'
      : 'Detailed work description extracted from Notice Inviting Tender (NIT). Review the commercial terms and key submission documents below before checking profile eligibility.');

  const keyDocs = Array.isArray(summary.keyDocumentsRequired) && summary.keyDocumentsRequired.length
    ? summary.keyDocumentsRequired
    : Array.isArray(summary.key_documents_required) && summary.key_documents_required.length
    ? summary.key_documents_required
    : (currentTender.requirements || [])
        .filter((r) => (r.category || '').toLowerCase() === 'statutory' || (r.title || '').toLowerCase().includes('certificate'))
        .slice(0, 6)
        .map((r) => r.title);

  const redFlags = Array.isArray(summary.redFlags) && summary.redFlags.length
    ? summary.redFlags
    : Array.isArray(summary.red_flags)
    ? summary.red_flags
    : [];

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* Status Banner for Processing or Failed Tenders */}
      {isProcessing && (
        <div
          style={{
            padding: '12px 16px',
            borderRadius: 10,
            background: 'rgba(245, 158, 11, 0.12)',
            border: '1px solid rgba(245, 158, 11, 0.35)',
            display: 'flex',
            alignItems: 'center',
            gap: 10,
            fontSize: 12.5,
            color: 'var(--text-primary)',
          }}
        >
          <Clock size={16} color="#f59e0b" />
          <div>
            <strong>Extraction in Progress:</strong> Your NIT PDF is being indexed and analyzed. Refresh in a few seconds if details are still populating.
          </div>
        </div>
      )}

      {isFailed && (
        <div
          style={{
            padding: '12px 16px',
            borderRadius: 10,
            background: 'rgba(239, 68, 68, 0.1)',
            border: '1px solid rgba(239, 68, 68, 0.35)',
            display: 'flex',
            alignItems: 'center',
            gap: 10,
            fontSize: 12.5,
            color: 'var(--text-primary)',
          }}
        >
          <AlertTriangle size={16} color="#ef4444" />
          <div>
            <strong>Processing Interrupted:</strong> The previous upload hit a server timeout or memory limit. Re-upload this PDF to run the updated low-memory parser.
          </div>
        </div>
      )}

      {/* 1. Tender Header Overview Card */}
      <div className="glass-pod" style={{ padding: 18 }}>
        <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 8, marginBottom: 8 }}>
          <span
            style={{
              fontSize: 10.5,
              fontWeight: 750,
              textTransform: 'uppercase',
              letterSpacing: '0.05em',
              padding: '3px 8px',
              borderRadius: 5,
              background: 'rgba(249, 115, 22, 0.12)',
              color: 'var(--accent-primary)',
            }}
          >
            Step 1 · Tender Summary
          </span>
          <span
            style={{
              fontSize: 11,
              fontFamily: 'var(--font-mono)',
              color: 'var(--text-muted)',
              padding: '2px 8px',
              borderRadius: 5,
              background: 'var(--bg-elevated)',
              border: '1px solid var(--border-subtle)',
            }}
          >
            Ref: {currentTender.refNo}
          </span>
          {summary.tender_category && (
            <span
              style={{
                fontSize: 11,
                fontWeight: 600,
                color: 'var(--text-secondary)',
                padding: '2px 8px',
                borderRadius: 5,
                background: 'var(--bg-elevated)',
              }}
            >
              {summary.tender_category}
            </span>
          )}
        </div>

        <h3
          style={{
            margin: '0 0 10px 0',
            fontSize: 16,
            fontWeight: 800,
            color: 'var(--text-primary)',
            lineHeight: 1.35,
          }}
        >
          {currentTender.title}
        </h3>

        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 16, fontSize: 12, color: 'var(--text-secondary)' }}>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
            <Building2 size={14} color="var(--accent-primary)" />
            <strong>Authority:</strong> {currentTender.authority}
          </span>
          <span style={{ display: 'inline-flex', alignItems: 'center', gap: 5 }}>
            <MapPin size={14} color="#10b981" />
            <strong>Location:</strong> {summary.location || currentTender.location || 'India'}
          </span>
        </div>
      </div>

      {/* 2. Major Commercial & Deadline KPIs Grid */}
      <div
        style={{
          display: 'grid',
          gridTemplateColumns: 'repeat(auto-fit, minmax(175px, 1fr))',
          gap: 10,
        }}
      >
        {/* Contract Value */}
        <div className="glass-pod" style={{ padding: '12px 14px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, color: 'var(--text-muted)', fontWeight: 700, textTransform: 'uppercase' }}>
            <IndianRupee size={13} color="var(--accent-primary)" /> Contract Value
          </div>
          <div style={{ fontSize: 19, fontWeight: 800, color: 'var(--text-primary)', fontFamily: 'var(--font-mono)', marginTop: 6 }}>
            {estValCr > 0 ? `₹${estValCr} Cr` : 'As per BOQ'}
          </div>
          <div style={{ fontSize: 11, color: 'var(--text-tertiary)', marginTop: 2 }}>
            Estimated Tender Cost
          </div>
        </div>

        {/* Submission Deadline */}
        <div className="glass-pod" style={{ padding: '12px 14px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, color: 'var(--text-muted)', fontWeight: 700, textTransform: 'uppercase' }}>
            <Calendar size={13} color="#3b82f6" /> Bid Deadline
          </div>
          <div style={{ fontSize: 16, fontWeight: 800, color: 'var(--text-primary)', fontFamily: 'var(--font-mono)', marginTop: 6 }}>
            {currentTender.closingDate || 'As per NIT'}
          </div>
          <div style={{ fontSize: 11, color: currentTender.daysLeft > 0 && currentTender.daysLeft <= 7 ? '#f59e0b' : 'var(--text-tertiary)', marginTop: 2 }}>
            {currentTender.daysLeft > 0 ? `${currentTender.daysLeft} days remaining` : 'Check portal schedule'}
          </div>
        </div>

        {/* EMD Value */}
        <div className="glass-pod" style={{ padding: '12px 14px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, color: 'var(--text-muted)', fontWeight: 700, textTransform: 'uppercase' }}>
            <ShieldCheck size={13} color="#10b981" /> EMD Value
          </div>
          <div style={{ fontSize: 19, fontWeight: 800, color: emdLakhs === 0 ? '#10b981' : 'var(--text-primary)', fontFamily: 'var(--font-mono)', marginTop: 6 }}>
            {emdLakhs > 0 ? `₹${emdLakhs} L` : 'NIL / Exempt'}
          </div>
          <div style={{ fontSize: 11, color: 'var(--text-tertiary)', marginTop: 2 }}>
            {emdLakhs > 0 ? 'BG / FDR / Online' : 'MSME / Udyam GFR-170'}
          </div>
        </div>

        {/* Tender Document Fee */}
        <div className="glass-pod" style={{ padding: '12px 14px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, color: 'var(--text-muted)', fontWeight: 700, textTransform: 'uppercase' }}>
            <Receipt size={13} color="var(--accent-primary)" /> Tender Doc Fee
          </div>
          <div style={{ fontSize: 17, fontWeight: 800, color: 'var(--text-primary)', fontFamily: 'var(--font-mono)', marginTop: 6 }}>
            {feeDisplay}
          </div>
          <div style={{ fontSize: 11, color: 'var(--text-tertiary)', marginTop: 2 }}>
            Non-refundable NIT Fee
          </div>
        </div>

        {/* Period & PBG */}
        <div className="glass-pod" style={{ padding: '12px 14px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, color: 'var(--text-muted)', fontWeight: 700, textTransform: 'uppercase' }}>
            <Clock size={13} color="#f59e0b" /> Duration & PBG
          </div>
          <div style={{ fontSize: 15, fontWeight: 800, color: 'var(--text-primary)', fontFamily: 'var(--font-mono)', marginTop: 6 }}>
            {currentTender.contractPeriodYears || 1} Yr · {currentTender.pbgPercent ?? 5}% PBG
          </div>
          <div style={{ fontSize: 11, color: 'var(--text-tertiary)', marginTop: 2 }}>
            Validity: {summary.bidValidityDays || 120}d · DLP: {summary.defectLiabilityMonths || 12}m
          </div>
        </div>

        {/* Evaluation Type */}
        <div className="glass-pod" style={{ padding: '12px 14px' }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 11, color: 'var(--text-muted)', fontWeight: 700, textTransform: 'uppercase' }}>
            <Scale size={13} color="#0ea5e9" /> Evaluation Mode
          </div>
          <div style={{ fontSize: 14.5, fontWeight: 800, color: 'var(--text-primary)', marginTop: 6 }}>
            {summary.evaluationMethod || currentTender.evaluationType || 'Two-Cover System'}
          </div>
          <div style={{ fontSize: 11, color: 'var(--text-tertiary)', marginTop: 2 }}>
            Technical + Financial Cover
          </div>
        </div>
      </div>

      {/* 3. Key Dates Strip (when available) */}
      {(summary.publish_date || summary.pre_bid_meeting_date || summary.closing_date_text) && (
        <div
          className="glass-pod"
          style={{
            padding: '10px 16px',
            display: 'flex',
            flexWrap: 'wrap',
            gap: 20,
            fontSize: 12,
            color: 'var(--text-secondary)',
          }}
        >
          {summary.publish_date && (
            <span>
              <strong>Published:</strong> {summary.publish_date}
            </span>
          )}
          {summary.pre_bid_meeting_date && (
            <span>
              <strong>Pre-Bid Meeting:</strong> {summary.pre_bid_meeting_date}
            </span>
          )}
          {summary.closing_date_text && (
            <span>
              <strong>Closing Time:</strong> {summary.closing_date_text}
            </span>
          )}
        </div>
      )}

      {/* 4. Detailed Work Scope */}
      <div className="glass-pod" style={{ padding: 18 }}>
        <div
          style={{
            display: 'flex',
            alignItems: 'center',
            gap: 8,
            fontSize: 13,
            fontWeight: 750,
            color: 'var(--text-primary)',
            marginBottom: 10,
          }}
        >
          <FileText size={16} color="var(--accent-primary)" />
          <span>Tender Details & Scope of Work</span>
        </div>
        <div
          style={{
            fontSize: 13,
            lineHeight: 1.65,
            color: 'var(--text-secondary)',
            whiteSpace: 'pre-wrap',
            background: 'var(--bg-surface)',
            border: '1px solid var(--border-subtle)',
            borderRadius: 8,
            padding: '12px 14px',
          }}
        >
          {detailedScope}
        </div>
      </div>

      {/* 5. Required Submission Documents & Risk Flags */}
      {(keyDocs.length > 0 || redFlags.length > 0) && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(260px, 1fr))', gap: 12 }}>
          {keyDocs.length > 0 && (
            <div className="glass-pod" style={{ padding: 16 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 7, fontSize: 12.5, fontWeight: 750, color: 'var(--text-primary)', marginBottom: 10 }}>
                <Layers size={15} color="#10b981" />
                <span>Key Documents Required</span>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                {keyDocs.map((doc, idx) => (
                  <div
                    key={idx}
                    style={{
                      display: 'flex',
                      alignItems: 'flex-start',
                      gap: 7,
                      fontSize: 12,
                      color: 'var(--text-secondary)',
                    }}
                  >
                    <CheckCircle2 size={13} color="#10b981" style={{ marginTop: 2, flexShrink: 0 }} />
                    <span>{doc}</span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {redFlags.length > 0 && (
            <div className="glass-pod" style={{ padding: 16, border: '1px solid rgba(239, 68, 68, 0.25)' }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 7, fontSize: 12.5, fontWeight: 750, color: '#ef4444', marginBottom: 10 }}>
                <AlertTriangle size={15} color="#ef4444" />
                <span>Restrictive Clauses & Risk Alerts ({redFlags.length})</span>
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
                {redFlags.map((flag, idx) => (
                  <div
                    key={idx}
                    style={{
                      fontSize: 12,
                      padding: '8px 10px',
                      borderRadius: 6,
                      background: 'rgba(239, 68, 68, 0.06)',
                      color: 'var(--text-secondary)',
                    }}
                  >
                    {typeof flag === 'string' ? (
                      flag
                    ) : (
                      <>
                        <strong style={{ color: 'var(--text-primary)' }}>{flag.title || flag.clause_ref || 'Risk Clause'}:</strong>{' '}
                        {flag.detail || flag.description || ''}
                      </>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      {/* 6. Next Step Call-to-Action: Check Profile Eligibility */}
      {onProceedToEligibility && (
        <div
          className="glass-pod"
          style={{
            padding: '14px 18px',
            display: 'flex',
            flexWrap: 'wrap',
            alignItems: 'center',
            justifyContent: 'space-between',
            gap: 12,
            border: '1px solid rgba(249, 115, 22, 0.35)',
            background: 'rgba(249, 115, 22, 0.05)',
          }}
        >
          <div>
            <div style={{ fontSize: 13, fontWeight: 750, color: 'var(--text-primary)' }}>
              Next Step: Verify Company Eligibility Against This Tender
            </div>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)', marginTop: 2 }}>
              Check your Company Profile & uploaded documents before spending AI credits on bid documentation.
            </div>
          </div>
          <button
            onClick={onProceedToEligibility}
            className="btn-agent btn-agent-primary"
            style={{
              padding: '9px 16px',
              fontSize: 12.5,
              fontWeight: 700,
              display: 'inline-flex',
              alignItems: 'center',
              gap: 7,
            }}
          >
            <span>Check Profile Eligibility</span>
            <ArrowRight size={14} />
          </button>
        </div>
      )}
    </div>
  );
}

export default TenderSummaryTab;
