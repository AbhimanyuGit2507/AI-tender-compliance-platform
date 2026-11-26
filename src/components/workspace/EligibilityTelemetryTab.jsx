import React from 'react';
import {
  ShieldCheck,
  CheckCircle2,
  AlertTriangle,
  ExternalLink,
  Users,
  Info,
  Check,
  Building2,
  Clock,
  HelpCircle,
} from 'lucide-react';

export function EligibilityTelemetryTab({
  currentTender,
  companyVault,
  liveCompliance,
  setJvModalOpen,
  navigate,
  transferTenderToVault,
}) {
  if (!currentTender) return null;

  // Document Ineligibility / Non-Tender Triage View
  if (currentTender.isInvalidDoc) {
    return (
      <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
        {/* Non-Tender Ineligibility Header */}
        <div
          className="glass-pod"
          style={{
            padding: 16,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'space-between',
            border: '1px solid #ef4444',
            background: 'rgba(239, 68, 68, 0.04)',
          }}
        >
          <div>
            <div style={{ fontSize: 11, color: '#ef4444', textTransform: 'uppercase', fontWeight: 700 }}>
              Document Ineligibility Assessment
            </div>
            <div
              style={{
                fontSize: 22,
                fontWeight: 800,
                fontFamily: 'var(--font-display)',
                letterSpacing: '-0.02em',
                color: '#ef4444',
                margin: '2px 0',
              }}
            >
              0% Score · Non-Tender File
            </div>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)', fontWeight: 600 }}>
              Personal identity document identified. No procurement criteria extracted.
            </div>
          </div>

          <div
            style={{
              width: 54,
              height: 54,
              borderRadius: '50%',
              background: 'rgba(239, 68, 68, 0.1)',
              border: '2px dashed #ef4444',
              display: 'flex',
              alignItems: 'center',
              justifyContent: 'center',
              fontSize: 16,
              fontWeight: 800,
              color: '#ef4444',
              fontFamily: 'var(--font-display)',
            }}
          >
            0%
          </div>
        </div>

        {/* Deficiencies Breakdown */}
        <div className="glass-pod" style={{ padding: 16, display: 'flex', flexDirection: 'column', gap: 12 }}>
          <div
            style={{
              fontSize: 12,
              fontWeight: 700,
              color: 'var(--text-primary)',
              textTransform: 'uppercase',
              letterSpacing: '0.04em',
            }}
          >
            Tender Requirement Deficiencies
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, fontSize: 12 }}>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                padding: '8px 10px',
                background: 'var(--bg-surface)',
                borderRadius: 6,
              }}
            >
              <span>Notice Inviting Tender (NIT) Ref No.</span>
              <span style={{ color: '#ef4444', fontWeight: 700 }}>MISSING (Personal ID)</span>
            </div>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                padding: '8px 10px',
                background: 'var(--bg-surface)',
                borderRadius: 6,
              }}
            >
              <span>Estimated Contract Value & EMD</span>
              <span style={{ color: '#ef4444', fontWeight: 700 }}>NOT APPLICABLE</span>
            </div>
            <div
              style={{
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'space-between',
                padding: '8px 10px',
                background: 'var(--bg-surface)',
                borderRadius: 6,
              }}
            >
              <span>Technical & Project Experience Criteria</span>
              <span style={{ color: '#ef4444', fontWeight: 700 }}>NOT DETECTED</span>
            </div>
          </div>
        </div>

        {/* Vault Integration Action Card */}
        <div className="glass-pod" style={{ padding: 16, border: '1px solid var(--accent-border)' }}>
          <div
            style={{
              fontSize: 12,
              fontWeight: 700,
              color: 'var(--accent-primary)',
              textTransform: 'uppercase',
              marginBottom: 8,
            }}
          >
            Recommended Action: Company Vault Integration
          </div>
          <p style={{ fontSize: 12, color: 'var(--text-secondary)', lineHeight: 1.5, marginBottom: 14 }}>
            In Indian public procurement, Director and Authorized Signatory identity credentials (Aadhaar/PAN) are mandatory attachments during digital bid signing. Transferring this document records{' '}
            <strong>{currentTender.identifiedSubject || 'Authorized Signatory'}</strong> in your evidence vault.
          </p>
          <button
            className="btn-agent btn-agent-primary"
            style={{
              width: '100%',
              justifyContent: 'center',
              padding: '9px 16px',
              fontSize: 12.5,
              background: 'var(--accent-primary)',
              borderColor: 'var(--accent-primary)',
              color: '#fff',
            }}
            onClick={async () => {
              if (transferTenderToVault) await transferTenderToVault(currentTender.id);
              navigate('/vault');
            }}
          >
            <ShieldCheck size={14} /> One-Click Transfer to Company Vault
          </button>
        </div>
      </div>
    );
  }

  // Procurement Math & Qualification Calculations
  const tenderVal = currentTender.estimatedValueCr || 0;
  const userTurnover = companyVault?.turnover3YrAvgCr || 0;
  const hasVaultTurnover = userTurnover > 0;
  const turnoverReq = tenderVal > 0 ? Number((tenderVal * 0.5).toFixed(2)) : 0;
  const turnoverRatio = turnoverReq > 0 && hasVaultTurnover ? Math.round((userTurnover / turnoverReq) * 100) : 0;
  const turnoverPassed = turnoverReq > 0 && hasVaultTurnover ? userTurnover >= turnoverReq : hasVaultTurnover;

  const N = currentTender.contractPeriodYears || 1.0;
  const maxTurnoverA = companyVault?.maxTurnoverACr || companyVault?.turnover3YrAvgCr || 0;
  const hasVaultCapacity = maxTurnoverA > 0;
  const existingCommitmentsB = companyVault?.existingCommitmentsBCr || 0;
  const availableBidCapacity = Math.max(0, 2 * maxTurnoverA * N - existingCommitmentsB);
  const capacityRatio = tenderVal > 0 && hasVaultCapacity ? Math.round((availableBidCapacity / tenderVal) * 100) : 0;
  const capacityPassed = tenderVal > 0 && hasVaultCapacity ? availableBidCapacity >= tenderVal : hasVaultCapacity;
  const capacitySurplus = (availableBidCapacity - tenderVal).toFixed(2);

  const readiness =
    liveCompliance?.readiness_score !== undefined
      ? liveCompliance.readiness_score
      : currentTender.readinessScore || 0;

  const profilePct =
    liveCompliance?.profile_completeness_pct ??
    companyVault?.profileCompletenessPct ??
    0;
  const analyzedDocs = liveCompliance?.analyzed_company_docs || companyVault?.documents || [];
  const missingDocs = liveCompliance?.missing_profile_docs || [];
  const disqReasons =
    liveCompliance?.disqualification_reasons ||
    currentTender.disqualificationReasons ||
    [];

  const backendVerdict =
    liveCompliance?.eligibility_verdict ||
    currentTender.eligibilityVerdict ||
    null;

  // Derive clear profile-backed verdict if backend verdict isn't populated yet
  const isNotEligible =
    backendVerdict === 'NOT_ELIGIBLE' ||
    (hasVaultTurnover && tenderVal > 0 && !turnoverPassed) ||
    (hasVaultCapacity && tenderVal > 0 && !capacityPassed);
  const isProfileIncomplete =
    backendVerdict === 'PROFILE_INCOMPLETE' || (!hasVaultTurnover && !hasVaultCapacity && analyzedDocs.length === 0);
  const isFullyQualified =
    backendVerdict === 'ELIGIBLE' ||
    (!isNotEligible && !isProfileIncomplete && readiness >= 70 && turnoverPassed && capacityPassed && hasVaultTurnover);

  const verdictColor = isNotEligible
    ? '#ef4444'
    : isFullyQualified
    ? '#10b981'
    : '#f59e0b';
  const verdictLabel = isNotEligible
    ? 'NOT ELIGIBLE — Credit Protection Active'
    : isProfileIncomplete
    ? 'PROFILE INCOMPLETE — Upload Company Docs'
    : isFullyQualified
    ? 'ELIGIBLE TO BID — Cleared'
    : 'CONDITIONALLY ELIGIBLE — Review Criteria';

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      {/* Executive Verdict Banner */}
      <div
        className="glass-pod"
        style={{
          padding: '18px 20px',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'space-between',
          border: `1px solid ${verdictColor}`,
          background: isNotEligible
            ? 'rgba(239, 68, 68, 0.06)'
            : isFullyQualified
            ? 'rgba(16, 185, 129, 0.06)'
            : 'rgba(245, 158, 11, 0.05)',
        }}
      >
        <div style={{ flex: 1, paddingRight: 16 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 4, flexWrap: 'wrap' }}>
            <span
              className={`badge-status ${isNotEligible ? 'fail' : isFullyQualified ? 'pass' : 'warn'}`}
              style={{ fontSize: 11, fontWeight: 750, textTransform: 'uppercase', letterSpacing: '0.04em', padding: '3px 9px' }}
            >
              {verdictLabel}
            </span>
            <span
              style={{
                fontSize: 11,
                fontFamily: 'var(--font-mono)',
                color: 'var(--text-secondary)',
                padding: '2px 7px',
                borderRadius: 4,
                background: 'var(--bg-elevated)',
              }}
            >
              Profile: {profilePct}% · {analyzedDocs.length} Docs Analyzed
            </span>
          </div>

          <div
            style={{
              fontSize: 22,
              fontWeight: 800,
              fontFamily: 'var(--font-display)',
              letterSpacing: '-0.02em',
              color: 'var(--text-primary)',
              margin: '3px 0 6px',
            }}
          >
            {isNotEligible
              ? `Not Eligible (${readiness}% Match)`
              : isProfileIncomplete
              ? 'Complete Company Profile to Evaluate'
              : readiness > 0
              ? `${readiness}% Eligibility Score`
              : 'Ready for Audit'}
          </div>

          <div style={{ fontSize: 12.5, color: 'var(--text-secondary)', lineHeight: 1.5 }}>
            {isNotEligible ? (
              <span style={{ color: '#ef4444', fontWeight: 600 }}>
                ⛔ Do NOT spend AI credits on bid documentation for this tender — company does not satisfy mandatory tender eligibility criteria.
              </span>
            ) : isProfileIncomplete ? (
              <span style={{ color: 'var(--status-warn-text)', fontWeight: 600 }}>
                Upload your GST, PAN, CA Turnover, and Work Experience certificates in Company Profile so AI can accurately verify eligibility.
              </span>
            ) : isFullyQualified ? (
              <span style={{ color: 'var(--status-pass-text)', fontWeight: 600 }}>
                ✓ Verified from Company Profile & uploaded documents: satisfies financial turnover, bid capacity, and statutory norms. Proceed to Bid Documentation.
              </span>
            ) : (
              'Review flagged conditions or upload missing supporting certificates in Company Profile to achieve full qualification.'
            )}
          </div>
        </div>

        <div
          style={{
            width: 64,
            height: 64,
            borderRadius: '50%',
            background: isNotEligible ? 'rgba(239, 68, 68, 0.14)' : isFullyQualified ? 'rgba(16, 185, 129, 0.15)' : 'var(--bg-elevated)',
            border: `3px solid ${verdictColor}`,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            fontSize: 19,
            fontWeight: 800,
            color: verdictColor,
            fontFamily: 'var(--font-mono)',
            flexShrink: 0,
          }}
        >
          {readiness > 0 ? `${readiness}%` : '—'}
        </div>
      </div>

      {/* Disqualification Reasons & Credit Protection Alert OR Profile Completeness Strip */}
      {(disqReasons.length > 0 || missingDocs.length > 0 || analyzedDocs.length > 0) && (
        <div
          className="glass-pod"
          style={{
            padding: 14,
            display: 'flex',
            flexDirection: 'column',
            gap: 10,
            border: disqReasons.length > 0 ? '1px solid rgba(239, 68, 68, 0.3)' : '1px solid var(--border-subtle)',
          }}
        >
          {disqReasons.length > 0 && (
            <div>
              <div style={{ fontSize: 12, fontWeight: 750, color: '#ef4444', marginBottom: 6, textTransform: 'uppercase' }}>
                ⛔ Disqualification Criteria Failed ({disqReasons.length})
              </div>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
                {disqReasons.map((reason, idx) => (
                  <div
                    key={idx}
                    style={{
                      fontSize: 12,
                      padding: '6px 10px',
                      borderRadius: 6,
                      background: 'rgba(239, 68, 68, 0.08)',
                      color: 'var(--text-primary)',
                    }}
                  >
                    • {reason}
                  </div>
                ))}
              </div>
            </div>
          )}

          <div style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', justifyContent: 'space-between', gap: 10 }}>
            <div style={{ fontSize: 12, color: 'var(--text-secondary)' }}>
              <strong>Company Profile Readiness:</strong> {profilePct}% ·{' '}
              {analyzedDocs.length > 0
                ? `${analyzedDocs.length} AI-analyzed documents verified`
                : 'No supporting documents uploaded yet'}
              {missingDocs.length > 0 && (
                <span style={{ color: '#f59e0b' }}>
                  {' '}· Missing: {missingDocs.slice(0, 3).map((d) => d.replace(/_/g, ' ')).join(', ')}
                  {missingDocs.length > 3 ? ` +${missingDocs.length - 3} more` : ''}
                </span>
              )}
            </div>
            <button
              onClick={() => navigate('/vault')}
              className="btn-agent btn-agent-primary"
              style={{ fontSize: 11.5, padding: '5px 12px', display: 'inline-flex', alignItems: 'center', gap: 5 }}
            >
              <Building2 size={13} />
              <span>{profilePct < 70 ? 'Complete Profile & Upload Docs →' : 'Manage Company Profile'}</span>
            </button>
          </div>
        </div>
      )}

      {/* Core Procurement Math Telemetry */}
      <div className="glass-pod" style={{ padding: 18, display: 'flex', flexDirection: 'column', gap: 16 }}>
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <div style={{ fontSize: 13, fontWeight: 700, color: 'var(--text-primary)', textTransform: 'uppercase', letterSpacing: '0.04em' }}>
              Statutory Procurement Math (CPWD / GFR Rules)
            </div>
            <div style={{ fontSize: 12, color: 'var(--text-muted)', marginTop: 2 }}>
              Evaluated dynamically against your verified Company Vault
            </div>
          </div>
          <button
            onClick={() => navigate('/vault')}
            className="btn-agent btn-agent-secondary"
            style={{ fontSize: 11.5, padding: '5px 10px', display: 'flex', alignItems: 'center', gap: 5 }}
          >
            <span>Edit Vault</span>
            <ExternalLink size={12} />
          </button>
        </div>

        {/* 1. 3-Year Average Turnover */}
        <div style={{ padding: '12px 14px', background: 'var(--bg-surface)', borderRadius: 9, border: '1px solid var(--border-subtle)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 6 }}>
            <span style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--text-primary)' }}>
              1. 3-Yr Financial Turnover (CPWD Cl. 4.2)
            </span>
            <span
              style={{
                fontFamily: 'var(--font-mono)',
                fontSize: 12.5,
                fontWeight: 700,
                color: !hasVaultTurnover ? 'var(--status-warn-text)' : turnoverPassed ? 'var(--status-pass-text)' : 'var(--status-warn-text)',
              }}
            >
              {!hasVaultTurnover
                ? 'Vault: Not Configured'
                : turnoverReq > 0
                ? `₹${userTurnover.toFixed(2)} Cr vs Req. ₹${turnoverReq.toFixed(2)} Cr (${turnoverRatio}%)`
                : `Vault Average: ₹${userTurnover.toFixed(2)} Cr`}
            </span>
          </div>

          <div className="telemetry-bar-track" style={{ height: 6, margin: '8px 0' }}>
            <div
              className="telemetry-bar-fill"
              style={{
                width: `${Math.min(100, turnoverRatio)}%`,
                background: !hasVaultTurnover ? '#f59e0b' : turnoverPassed ? '#10b981' : '#f59e0b',
              }}
            />
          </div>

          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, color: 'var(--text-secondary)' }}>
            <span>Statutory Requirement: 50% of annual tender value</span>
            <span style={{ fontWeight: 600, color: !hasVaultTurnover ? '#f59e0b' : turnoverPassed ? '#10b981' : '#f59e0b' }}>
              {!hasVaultTurnover
                ? '○ PENDING VAULT SETUP · Add 3-Yr Audited Turnover'
                : turnoverReq > 0
                ? turnoverPassed
                  ? `✓ QUALIFIED (Surplus: +₹${(userTurnover - turnoverReq).toFixed(2)} Cr)`
                  : '⚠️ Shortfall in turnover'
                : '✓ Turnover recorded'}
            </span>
          </div>
        </div>

        {/* 2. Assessed Available Bid Capacity */}
        <div style={{ padding: '12px 14px', background: 'var(--bg-surface)', borderRadius: 9, border: '1px solid var(--border-subtle)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 6 }}>
            <span style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--text-primary)' }}>
              2. Available Bid Capacity: 2 × A × N - B
            </span>
            <span
              style={{
                fontFamily: 'var(--font-mono)',
                fontSize: 12.5,
                fontWeight: 700,
                color: !hasVaultCapacity ? 'var(--status-warn-text)' : capacityPassed ? 'var(--status-pass-text)' : 'var(--status-warn-text)',
              }}
            >
              {!hasVaultCapacity
                ? 'Vault: Pending Setup'
                : tenderVal > 0
                ? `₹${availableBidCapacity.toFixed(2)} Cr vs Tender ₹${tenderVal.toFixed(2)} Cr`
                : `Assessed Capacity: ₹${availableBidCapacity.toFixed(2)} Cr`}
            </span>
          </div>

          <div className="telemetry-bar-track" style={{ height: 6, margin: '8px 0' }}>
            <div
              className="telemetry-bar-fill"
              style={{
                width: `${Math.min(100, capacityRatio)}%`,
                background: !hasVaultCapacity ? '#f59e0b' : capacityPassed ? '#10b981' : '#ef4444',
              }}
            />
          </div>

          {/* Formula Parameter Details */}
          <div
            style={{
              padding: '8px 10px',
              background: 'var(--bg-elevated)',
              borderRadius: 7,
              fontSize: 12,
              color: 'var(--text-secondary)',
              marginTop: 8,
              display: 'flex',
              flexDirection: 'column',
              gap: 4,
            }}
          >
            <div style={{ display: 'flex', justifyContent: 'space-between' }}>
              <span>
                <strong>A</strong> (Peak turnover compounded @ 10%/yr): <strong>₹{maxTurnoverA.toFixed(2)} Cr</strong>
              </span>
              <span>
                <strong>N</strong> (Completion Period): <strong>{N} Years</strong>
              </span>
            </div>
            <div style={{ display: 'flex', justifyContent: 'space-between' }}>
              <span>
                <strong>B</strong> (Existing commitments on hand): <strong>₹{existingCommitmentsB.toFixed(2)} Cr</strong>
              </span>
              <span style={{ fontWeight: 700, color: !hasVaultCapacity ? '#f59e0b' : capacityPassed ? '#10b981' : '#ef4444' }}>
                {!hasVaultCapacity
                  ? '○ Vault profile required'
                  : capacityPassed
                  ? `Headroom: +₹${capacitySurplus} Cr`
                  : `Shortfall: -₹${Math.abs(Number(capacitySurplus))} Cr`}
              </span>
            </div>
          </div>

          <div style={{ display: 'flex', justifyContent: 'flex-end', marginTop: 10 }}>
            <button
              onClick={() => setJvModalOpen(true)}
              style={{
                padding: '6px 12px',
                borderRadius: 7,
                background: 'rgba(139, 92, 246, 0.14)',
                border: '1px solid rgba(139, 92, 246, 0.35)',
                color: '#c4b5fd',
                fontSize: 12,
                fontWeight: 600,
                cursor: 'pointer',
                display: 'flex',
                alignItems: 'center',
                gap: 6,
              }}
            >
              <Users size={14} /> Test Joint Venture (JV) Split Solver
            </button>
          </div>
        </div>

        {/* 3. Bank Guarantee & EMD Rule Audit Card */}
        <div
          style={{
            padding: '12px 14px',
            background: 'var(--bg-surface)',
            border: '1px solid var(--border-subtle)',
            borderRadius: 9,
            fontSize: 12.5,
          }}
        >
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 6 }}>
            <span style={{ fontWeight: 700, color: 'var(--text-primary)', fontSize: 13.5 }}>
              3. Bank Guarantee & EMD Mandate
            </span>
            <span
              style={{
                color: currentTender.emdLakhs === 0 ? '#10b981' : '#f59e0b',
                fontWeight: 700,
                fontFamily: 'var(--font-mono)',
                fontSize: 12,
              }}
            >
              {currentTender.emdLakhs === 0 ? '✓ NIL EMD / Exempted' : `Req. Validity: 165 Days (120+45)`}
            </span>
          </div>
          <div style={{ color: 'var(--text-secondary)', lineHeight: 1.5, fontSize: 12 }}>
            {currentTender.emdLakhs === 0 ? (
              <span>
                <strong style={{ color: '#10b981' }}>✓ EMD Exemption Verified:</strong> Notice Inviting Tender specifies NIL EMD / Exemption. Contractor must submit the statutory Bid Security Declaration Form (Annexure-C as per Rule 170 GFR 2017) on official letterhead.
              </span>
            ) : (
              <span>
                <strong>EMD Mandate:</strong> EMD of ₹{currentTender.emdLakhs} Lakhs is payable via Bank Guarantee / FDR / Demand Draft. SFMS transmission must be verified at the designated nodal branch.
              </span>
            )}
          </div>
        </div>

        {/* 4. Past Experience (CPWD 3/2/1 Rule) */}
        <div style={{ padding: '12px 14px', background: 'var(--bg-surface)', borderRadius: 9, border: '1px solid var(--border-subtle)' }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', marginBottom: 6 }}>
            <span style={{ fontSize: 13.5, fontWeight: 700, color: 'var(--text-primary)' }}>
              4. Similar Experience (CPWD 3/2/1 Rule)
            </span>
            <span style={{ fontFamily: 'var(--font-mono)', color: 'var(--text-muted)', fontSize: 12 }}>
              {companyVault?.projects?.length || 0} Projects Recorded
            </span>
          </div>

          <div style={{ fontSize: 11.5, color: 'var(--text-muted)', marginBottom: 8, lineHeight: 1.4 }}>
            Threshold: 1 work ≥ 80% (₹{(tenderVal * 0.8).toFixed(2)} Cr) OR 2 works ≥ 60% (₹{(tenderVal * 0.6).toFixed(2)} Cr) OR 3 works ≥ 40% (₹{(tenderVal * 0.4).toFixed(2)} Cr)
          </div>

          {companyVault?.projects && companyVault.projects.length > 0 ? (
            <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
              {companyVault.projects.map((proj, pIdx) => {
                const meetsThreshold = tenderVal > 0 ? proj.valueCr >= tenderVal * 0.4 : true;
                return (
                  <div key={pIdx}>
                    <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, color: 'var(--text-secondary)' }}>
                      <span>{proj.name} ({proj.year || 'Completed'})</span>
                      <span style={{ fontFamily: 'var(--font-mono)', fontWeight: 600, color: meetsThreshold ? '#10b981' : 'var(--text-primary)' }}>
                        ₹{proj.valueCr} Cr {meetsThreshold ? '· QUALIFIED' : ''}
                      </span>
                    </div>
                    <div className="telemetry-bar-track" style={{ height: 5, marginTop: 3 }}>
                      <div
                        className="telemetry-bar-fill"
                        style={{
                          width: `${Math.min(100, tenderVal > 0 ? Math.round((proj.valueCr / (tenderVal * 0.5)) * 100) : 100)}%`,
                          background: meetsThreshold ? '#10b981' : 'var(--text-muted)',
                        }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            <div style={{ padding: '9px 12px', background: 'var(--bg-elevated)', borderRadius: 7, fontSize: 12, color: 'var(--text-secondary)' }}>
              No past project completion certificates linked in Vault. Add them to automatically satisfy experience checks.
            </div>
          )}
        </div>
      </div>

      {/* Mandatory Statutory Checklist */}
      <div className="glass-pod" style={{ padding: 16 }}>
        <div style={{ fontSize: 12, fontWeight: 700, color: 'var(--text-primary)', textTransform: 'uppercase', marginBottom: 10 }}>
          Mandatory Statutory Submission Checklist
        </div>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {[
            'Company Incorporation Certificate & Memorandum of Association (MoA)',
            'Valid GST Registration & Up-to-Date GSTR-3B Returns',
            'Permanent Account Number (PAN) Card of Company',
            '3-Year Audited Balance Sheets and P&L Statements with CA UDIN',
            'Bankers Solvency Certificate / Working Capital Limit Certificate',
            'Non-Blacklisting / Debarment Undertaking on Non-Judicial Stamp Paper',
          ].map((item, idx) => (
            <div
              key={idx}
              style={{
                display: 'flex',
                alignItems: 'flex-start',
                gap: 8,
                fontSize: 12,
                padding: '6px 8px',
                background: 'var(--bg-surface)',
                borderRadius: 6,
              }}
            >
              <CheckCircle2 size={14} color="#10b981" style={{ marginTop: 2, flexShrink: 0 }} />
              <span style={{ color: 'var(--text-secondary)' }}>{item}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

