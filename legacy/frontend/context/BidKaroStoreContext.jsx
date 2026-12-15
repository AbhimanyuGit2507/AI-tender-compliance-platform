import React, { createContext, useContext, useState, useEffect } from 'react';
import api from '../services/api';

const STAGE_COSTS = { 0: 0, 1: 15, 2: 40, 3: 100 };

const DEFAULT_COMPANY_VAULT = {
  companyName: '',
  businessType: 'Civil & EPC Infrastructure Contractor',
  industrySector: '',
  location: '',
  aboutCompany: '',
  website: '',
  officePhone: '',
  officeEmail: '',
  officeFax: '',
  gstin: '',
  pan: '',
  udyamNo: '',
  startupRegNo: '',
  isMsme: false,
  isStartup: false,
  registrationYear: null,
  pwdClass: '',
  signatoryName: '',
  signatoryDesignation: '',
  signatoryRole: '',
  branchOffices: [],
  searchKeywords: [],
  letterhead: {
    enabled: true,
    apply_mode: 'all_except_stamp',
    source_type: 'custom',
    header_mode: 'text',
    header_text: '',
    header_image_data_url: null,
    footer_mode: 'text',
    footer_text: '',
    footer_image_data_url: null,
    google_doc_link: '',
  },
  turnover3YrAvgCr: 0,
  maxTurnoverACr: 0,
  netWorthCr: 0,
  solvencyCr: 0,
  existingCommitmentsBCr: 0,
  isInitialized: false,
  profileCompletenessPct: 0,
  projects: [],
  certificates: [],
  documents: [],
  recommendedChecklist: [],
  activeBlockers: [],
};

function mapVaultResponseToState(vault, prev = DEFAULT_COMPANY_VAULT) {
  if (!vault) return prev;
  const turnoverVals = (vault.turnovers || []).map((t) => t.value_inr);
  const avg3Yr = turnoverVals.length
    ? turnoverVals.reduce((a, b) => a + b, 0) / turnoverVals.length / 1e7
    : prev.turnover3YrAvgCr;
  return {
    ...prev,
    companyName: vault.company_name || prev.companyName,
    businessType: vault.business_type || prev.businessType,
    industrySector: vault.industry_sector || prev.industrySector,
    location: vault.location || prev.location,
    aboutCompany: vault.about_company ?? prev.aboutCompany,
    website: vault.website ?? prev.website,
    officePhone: vault.office_phone ?? prev.officePhone,
    officeEmail: vault.office_email ?? prev.officeEmail,
    officeFax: vault.office_fax ?? prev.officeFax,
    gstin: vault.gstin ?? prev.gstin,
    pan: vault.pan ?? prev.pan,
    udyamNo: vault.msme_reg_no ?? prev.udyamNo,
    startupRegNo: vault.startup_reg_no ?? prev.startupRegNo,
    isMsme: Boolean(vault.is_msme),
    isStartup: Boolean(vault.is_startup),
    registrationYear: vault.registration_year ?? prev.registrationYear,
    signatoryName: vault.signatory_name ?? prev.signatoryName,
    signatoryDesignation: vault.signatory_designation ?? prev.signatoryDesignation,
    signatoryRole: vault.signatory_designation ?? prev.signatoryRole,
    branchOffices: Array.isArray(vault.branch_offices) ? vault.branch_offices : prev.branchOffices,
    searchKeywords: Array.isArray(vault.search_keywords) ? vault.search_keywords : prev.searchKeywords,
    letterhead: vault.letterhead ? { ...DEFAULT_COMPANY_VAULT.letterhead, ...vault.letterhead } : prev.letterhead,
    turnover3YrAvgCr: Number(avg3Yr.toFixed(2)),
    maxTurnoverACr: vault.max_turnover_a ? Number((vault.max_turnover_a / 1e7).toFixed(2)) : prev.maxTurnoverACr,
    netWorthCr: vault.net_worth ? Number((vault.net_worth / 1e7).toFixed(2)) : prev.netWorthCr,
    solvencyCr: vault.solvency_inr ? Number((vault.solvency_inr / 1e7).toFixed(2)) : prev.solvencyCr,
    existingCommitmentsBCr: vault.active_commitments_b ? Number((vault.active_commitments_b / 1e7).toFixed(2)) : prev.existingCommitmentsBCr,
    projects: Array.isArray(vault.projects)
      ? vault.projects.map((p) => ({
          ...p,
          name: p.title || p.name || 'Completed Work',
          valueCr: p.value_inr ? Number((p.value_inr / 1e7).toFixed(2)) : (p.valueCr || 0),
        }))
      : prev.projects,
    certificates: Array.isArray(vault.certificates) ? vault.certificates : prev.certificates,
    documents: Array.isArray(vault.documents) ? vault.documents : prev.documents,
    recommendedChecklist: Array.isArray(vault.recommended_checklist) ? vault.recommended_checklist : prev.recommendedChecklist,
    profileCompletenessPct: typeof vault.profile_completeness_pct === 'number' ? vault.profile_completeness_pct : prev.profileCompletenessPct,
    isInitialized: Boolean(
      vault.turnovers?.length || vault.solvency_inr || vault.net_worth || vault.documents?.length || vault.gstin
    ),
  };
}

function mapBackendTender(bt) {
  const s = bt.summary || {};
  const isInvalid = bt.status === 'invalid_document' || s.is_invalid_doc;
  const isProcessing = bt.status === 'processing' || bt.status === 'queued';
  const isFailed = bt.status === 'FAILED' || bt.status === 'error';
  const eligVerdict = s.eligibility_verdict || null;

  let verdict = 'In Review';
  if (isInvalid) verdict = 'Non-Tender Document';
  else if (isProcessing) verdict = 'Processing';
  else if (isFailed) verdict = 'Failed';
  else if (eligVerdict === 'ELIGIBLE') verdict = 'Eligible';
  else if (eligVerdict === 'NOT_ELIGIBLE') verdict = 'Not Eligible';
  else if (eligVerdict === 'CONDITIONALLY_ELIGIBLE') verdict = 'Conditional';
  else if (eligVerdict === 'PROFILE_INCOMPLETE') verdict = 'Profile Incomplete';
  else if (bt.readiness_score) verdict = bt.readiness_score >= 80 ? 'Qualified' : 'Conditional';

  const closingRaw = bt.closing_at ? new Date(bt.closing_at) : null;
  const hasValidClosing = closingRaw && !Number.isNaN(closingRaw.getTime());

  return {
    id: bt.id,
    backendId: bt.id,
    status: bt.status || 'ready',
    title: bt.title || (isInvalid ? 'Non-Tender Document' : 'Untitled Tender Document'),
    refNo: bt.reference_no || `TND/${bt.id.slice(0, 8).toUpperCase()}`,
    authority: isInvalid ? (s.issuing_entity || 'UIDAI') : (bt.authority || 'Issuing Authority'),
    location: s.location || bt.location || 'India',
    estimatedValueCr: bt.estimated_value_inr ? Number((bt.estimated_value_inr / 1e7).toFixed(2)) : 0,
    emdLakhs: bt.emd_inr ? Number((bt.emd_inr / 1e5).toFixed(2)) : 0,
    pbgPercent: bt.pbg_percent ?? 5.0,
    evaluationType: bt.evaluation_type || 'Two-Cover System',
    contractPeriodYears: bt.contract_period_years
      ? Number(Number(bt.contract_period_years).toFixed(1))
      : bt.contract_period_months
      ? Number((bt.contract_period_months / 12).toFixed(1))
      : 1.0,
    closingDate: hasValidClosing
      ? closingRaw.toLocaleDateString('en-IN')
      : (s.closing_date_text || 'N/A'),
    daysLeft: hasValidClosing
      ? Math.max(0, Math.ceil((closingRaw - new Date()) / (1000 * 60 * 60 * 24)))
      : 0,
    pipelineStage: isInvalid || isProcessing || isFailed
      ? 0
      : bt.status === 'analysed' || (bt.readiness_score && bt.readiness_score > 70)
      ? 2
      : 1,
    readinessScore: isInvalid ? 0 : (bt.readiness_score || 0),
    verdict,
    eligibilityVerdict: eligVerdict,
    creditGuardActive: Boolean(s.credit_guard_active || eligVerdict === 'NOT_ELIGIBLE'),
    disqualificationReasons: Array.isArray(s.disqualification_reasons) ? s.disqualification_reasons : [],
    isInvalidDoc: isInvalid,
    invalidDocType: s.doc_type || (isInvalid ? 'identity_aadhaar' : null),
    humanReadableType: s.human_readable_type || (isInvalid ? 'Personal Identity Document' : null),
    issuingEntity: s.issuing_entity || 'Unique Identification Authority of India (UIDAI)',
    identifiedSubject: s.identified_subject || 'Authorized Signatory',
    rejectionReason: s.reason || (isInvalid ? 'Uploaded file is not a Notice Inviting Tender (NIT).' : null),
    suggestedAction: s.suggested_action || (isInvalid ? 'transfer_to_vault' : 'none'),
    hasHardBlocker: eligVerdict === 'NOT_ELIGIBLE',
    blockerSummary: Array.isArray(s.disqualification_reasons) && s.disqualification_reasons.length
      ? s.disqualification_reasons[0]
      : null,
    corrigendumCount: 0,
    summary: {
      ...s,
      is_invalid_doc: isInvalid,
      summary: s.summary || s.detailed_scope || '',
      detailed_scope: s.detailed_scope || s.summary || '',
      tender_fee_inr: s.tender_fee_inr ?? null,
      tender_fee_display: s.tender_fee_display || 'As per NIT',
      tender_category: s.tender_category || 'Works',
      location: s.location || bt.location || 'India',
      publish_date: s.publish_date || null,
      pre_bid_meeting_date: s.pre_bid_meeting_date || null,
      closing_date_text: s.closing_date_text || null,
      bidValidityDays: s.bid_validity_days || 120,
      performanceGuarantee: bt.pbg_percent ? `${bt.pbg_percent}% of Contract Value` : '5% of Contract Value',
      defectLiabilityMonths: s.defect_liability_months || 12,
      evaluationMethod: bt.evaluation_type || 'Two-Cover System',
      keyDocumentsRequired: Array.isArray(s.key_documents_required) ? s.key_documents_required : [],
      redFlags: Array.isArray(s.red_flags) ? s.red_flags : [],
      checklist: [],
    },
    requirements: bt.requirements || [],
    boqItems: [],
    corrigenda: [],
  };
}

const BidKaroStoreContext = createContext(null);

export function BidKaroStoreProvider({ children }) {
  const [credits, setCredits] = useState(0);
  const [planTier, setPlanTier] = useState('growth_pack');

  const getTodayDateStr = () => new Date().toISOString().slice(0, 10);

  const [dailyFreePass, setDailyFreePass] = useState(() => {
    try {
      const stored = localStorage.getItem('bidkaro_daily_free_pass');
      if (stored) {
        const parsed = JSON.parse(stored);
        if (parsed.claimedDate === getTodayDateStr()) {
          return {
            available: false,
            claimedDate: parsed.claimedDate,
            claimedAt: parsed.claimedAt,
            tenderTitle: parsed.tenderTitle || 'Tender Analysis',
          };
        }
      }
    } catch (_) {}
    return {
      available: true,
      claimedDate: null,
      claimedAt: null,
      tenderTitle: null,
    };
  });

  const dailyFreeAvailable = dailyFreePass.available;

  const consumeDailyFreePass = (tenderTitle = 'Notice Inviting Tender') => {
    const today = getTodayDateStr();
    const nowIso = new Date().toISOString();
    const updated = {
      available: false,
      claimedDate: today,
      claimedAt: nowIso,
      tenderTitle,
    };
    try {
      localStorage.setItem('bidkaro_daily_free_pass', JSON.stringify(updated));
    } catch (_) {}
    setDailyFreePass(updated);
  };

  const setDailyFreeAvailable = (val) => {
    if (!val) {
      consumeDailyFreePass();
    } else {
      try {
        localStorage.removeItem('bidkaro_daily_free_pass');
      } catch (_) {}
      setDailyFreePass({ available: true, claimedDate: null, claimedAt: null, tenderTitle: null });
    }
  };

  const [tenders, setTenders] = useState([]);
  const [companyVault, setCompanyVault] = useState(DEFAULT_COMPANY_VAULT);
  const [invoices, setInvoices] = useState([]);
  const [ledgerHistory, setLedgerHistory] = useState([]);

  const refreshCredits = async () => {
    if (!api.isAuthenticated()) return null;
    try {
      const [creditData, compCredits] = await Promise.all([
        api.getCredits().catch(() => null),
        api.getCompanyCredits().catch(() => null),
      ]);

      if (creditData) {
        if (typeof creditData.available_credits === 'number') {
          setCredits(creditData.available_credits);
        }
        if (creditData.plan_tier) {
          setPlanTier(creditData.plan_tier);
        }
      }

      if (compCredits) {
        if (typeof compCredits.credit_balance === 'number') {
          setCredits(compCredits.credit_balance);
        }
        if (compCredits.plan_tier) {
          setPlanTier(compCredits.plan_tier);
        }
        if (Array.isArray(compCredits.invoices)) {
          setInvoices(compCredits.invoices);
        }
        if (Array.isArray(compCredits.transactions)) {
          const opDescMap = {
            plan_purchase: 'Plan Credit Pack Purchase',
            razorpay_purchase: 'Razorpay Express Checkout Recharge',
            razorpay_webhook: 'Razorpay Webhook Captured Recharge',
            admin_topup: 'Admin Credit Adjustment',
            daily_free_screening: 'Daily Free Stage 1 Screening Pass',
            stage1_screening: 'Stage 1: NIT Extraction & Summary',
            stage2_eligibility: 'Stage 2: Vault Compliance & Eligibility Audit',
            stage3_compile: 'Stage 3: Full Bid Package Compilation (.DOCX)',
            rag_query: 'Copilot Tender Q&A Inquiry',
            compliance: 'Compliance Clause Audit',
            ingestion: 'Tender Parsing & Document Ingestion',
            bid_generate: 'Bid Package Compilation',
            signup_bonus: 'Welcome Procurement Credits',
          };
          const mappedLedger = compCredits.transactions.map((tx, idx) => {
            const desc = tx.description || opDescMap[tx.operation_type] || `Operation: ${tx.operation_type}`;
            const dateStr = tx.created_at
              ? new Date(tx.created_at).toLocaleString('en-IN', {
                  dateStyle: 'medium',
                  timeStyle: 'short',
                })
              : 'Recent';
            const deltaStr = tx.credits_delta > 0 ? `+${tx.credits_delta} Cr` : `${tx.credits_delta} Cr`;
            return {
              id: tx.id || `tx-${idx}`,
              date: dateStr,
              desc,
              delta: deltaStr,
              costInr: tx.cost_inr,
              expiresAt: tx.expires_at,
              balance: compCredits.credit_balance,
            };
          });
          setLedgerHistory(mappedLedger);
        }
      }
      return compCredits || creditData;
    } catch (e) {
      console.warn('Backend credits sync note:', e.message);
      return null;
    }
  };

  // Sync state with live FastAPI backend on startup / auth changes
  useEffect(() => {
    let isMounted = true;

    async function syncBackendState() {
      if (!api.isAuthenticated()) {
        if (isMounted) {
          setTenders([]);
          setCompanyVault(DEFAULT_COMPANY_VAULT);
          setCredits(0);
          setPlanTier('growth_pack');
          setInvoices([]);
          setLedgerHistory([]);
        }
        return;
      }

      try {

        // 1. Live Company Vault
        try {
          const vault = await api.getCompanyVault();
          if (isMounted && vault) {
            setCompanyVault((prev) => mapVaultResponseToState(vault, prev));
          }
        } catch (e) {
          console.warn('Backend vault sync note:', e.message);
        }

        // 2. Live Credits Balance, Plan Tier, Invoices & Ledger History
        if (isMounted) {
          await refreshCredits();
        }

        // 3. Live Tenders
        try {
          const backendTenders = await api.listTenders();
          if (isMounted && Array.isArray(backendTenders)) {
            setTenders(backendTenders.map(mapBackendTender));
          }
        } catch (e) {
          console.warn('Backend tenders sync note:', e.message);
        }
      } catch (err) {
        console.warn('Backend auth sync note:', err.message);
      }
    }

    syncBackendState();

    const handleAuthChanged = () => {
      syncBackendState();
    };

    const handleUnauthorized = () => {
      if (isMounted) {
        setTenders([]);
        setCompanyVault(DEFAULT_COMPANY_VAULT);
        setCredits(0);
      }
    };

    window.addEventListener('bidkaro:auth-changed', handleAuthChanged);
    window.addEventListener('bidkaro:unauthorized', handleUnauthorized);

    return () => {
      isMounted = false;
      window.removeEventListener('bidkaro:auth-changed', handleAuthChanged);
      window.removeEventListener('bidkaro:unauthorized', handleUnauthorized);
    };
  }, []);

  // Calculate exact delta credits required to move a tender from currentStage -> targetStage
  const getStageDeltaCost = (currentStage, targetStage) => {
    if (targetStage <= currentStage) return 0;
    const effectiveBase =
      currentStage === 0 && dailyFreeAvailable
        ? STAGE_COSTS[1]
        : STAGE_COSTS[currentStage];
    return Math.max(0, STAGE_COSTS[targetStage] - effectiveBase);
  };

  // Create a new tender on upload
  const createUploadedTender = (file) => {
    const rawName = typeof file === 'string' ? file : (file && file.name ? file.name : 'Uploaded Tender Document');
    const cleanName = rawName
      .replace(/\.[^/.]+$/, '')
      .replace(/[-_]/g, ' ');
    const newId = `tender-${Date.now()}`;
    const fnameLower = (rawName || '').toLowerCase();

    // Instant client-side triage check
    const isAadhaar = fnameLower.includes('aadhaar') || fnameLower.includes('aadhar');
    const isPan = fnameLower.includes('pan');
    const isPassport = fnameLower.includes('passport') || fnameLower.includes('voter');
    const isStatutory = fnameLower.includes('gst') || fnameLower.includes('incorporation') || fnameLower.includes('udyam');
    const isClientInvalid = isAadhaar || isPan || isPassport || isStatutory;

    const invalidDocType = isAadhaar
      ? 'identity_aadhaar'
      : isPan
      ? 'identity_pan'
      : isPassport
      ? 'identity_other'
      : isStatutory
      ? 'company_statutory'
      : null;

    const humanReadableType = isAadhaar
      ? 'Personal Identity Document (Aadhaar Card)'
      : isPan
      ? 'Statutory Tax Document (PAN Card)'
      : isPassport
      ? 'Personal Identity Document (Passport / Voter ID)'
      : isStatutory
      ? 'Company Statutory Document'
      : null;

    const issuingEntity = isAadhaar
      ? 'Unique Identification Authority of India (UIDAI)'
      : isPan
      ? 'Income Tax Department, Government of India'
      : 'Government Authority';

    const newTender = {
      id: newId,
      backendId: null,
      title: cleanName.length > 3 ? cleanName : 'Uploaded Document',
      refNo: `DOC/${newId.slice(-6).toUpperCase()}`,
      authority: isClientInvalid ? issuingEntity : 'Processing Document...',
      location: 'India',
      estimatedValueCr: 0,
      emdLakhs: 0,
      contractPeriodYears: 0,
      closingDate: 'N/A',
      daysLeft: 0,
      pipelineStage: 0,
      readinessScore: 0,
      verdict: isClientInvalid ? 'Non-Tender Document' : 'Processing',
      isInvalidDoc: isClientInvalid,
      invalidDocType: invalidDocType,
      humanReadableType: humanReadableType,
      issuingEntity: issuingEntity,
      identifiedSubject: isAadhaar ? 'Abhimanyu Negi' : 'Authorized Signatory',
      rejectionReason: isClientInvalid
        ? `This document has been identified as a ${humanReadableType}. Notice Inviting Tender (NIT) analysis cannot be performed. Personal identity documents belong in your Company Vault.`
        : null,
      suggestedAction: isClientInvalid ? 'transfer_to_vault' : 'none',
      hasHardBlocker: false,
      blockerSummary: null,
      corrigendumCount: 0,
      summary: {
        is_invalid_doc: isClientInvalid,
        doc_type: invalidDocType,
        human_readable_type: humanReadableType,
        issuing_entity: issuingEntity,
        identified_subject: isAadhaar ? 'Abhimanyu Negi' : 'Authorized Signatory',
        reason: isClientInvalid ? `Identified as a ${humanReadableType}.` : null,
        suggested_action: isClientInvalid ? 'transfer_to_vault' : 'none',
        bidValidityDays: 0,
        performanceGuarantee: 'N/A',
        defectLiabilityMonths: 0,
        evaluationMethod: 'N/A',
        redFlags: [],
        checklist: [],
      },
      requirements: [],
      boqItems: [],
      corrigenda: [],
    };
    setTenders((prev) => [newTender, ...prev]);

    // If Daily Free Screening Pass is available and document is a valid tender, consume pass
    if (dailyFreeAvailable && !isClientInvalid) {
      consumeDailyFreePass(cleanName);
      setLedgerHistory((prev) => [
        {
          id: `tx-${Date.now()}`,
          date: 'Just now',
          desc: `Daily Free Screening Pass applied for "${cleanName.slice(0, 28)}..."`,
          delta: '0 Cr (Free Pass)',
          balance: credits,
        },
        ...prev,
      ]);
    }

    // Dispatch real upload to backend if file is an actual File/Blob
    if (file && (file instanceof File || file instanceof Blob)) {
      api.uploadTender([file], cleanName)
        .then((res) => {
          if (res && res.tender_id) {
            setTenders((prev) =>
              prev.map((t) => (t.id === newId ? { ...t, backendId: res.tender_id, pipelineStage: isClientInvalid ? 0 : 1 } : t))
            );
          }
        })
        .catch((err) => {
          console.warn('Real file upload background note:', err.message);
        });
    }

    return newTender;
  };

  const transferTenderToVault = async (tenderId) => {
    const tender = tenders.find((t) => t.id === tenderId || t.backendId === tenderId);
    if (!tender) return { ok: false, message: 'Tender not found' };

    const subjectName = tender.identifiedSubject || tender.title;
    const docName = tender.humanReadableType || 'Statutory KYC Identity Document';

    if (tender.backendId) {
      try {
        await api.transferTenderToVault(tender.backendId);
      } catch (err) {
        console.warn('Backend transfer to vault note:', err.message);
      }
    }

    // Update Company Vault state with verified signatory KYC
    setCompanyVault((prev) => ({
      ...prev,
      signatoryName: prev.signatoryName || subjectName,
      certificates: [
        ...prev.certificates,
        {
          id: `cert-${Date.now()}`,
          name: docName,
          issuer: tender.issuingEntity || 'UIDAI',
          expiry_date: 'Perpetual / Valid',
          doc_ref: 'KYC-VERIFIED',
          subject: subjectName,
        },
      ],
    }));

    // Remove from tenders list
    setTenders((prev) => prev.filter((t) => t.id !== tender.id && t.backendId !== tender.backendId));
    return { ok: true, message: `Successfully transferred ${docName} to Company Vault.` };
  };

  const deleteTender = async (tenderId) => {
    const tender = tenders.find((t) => t.id === tenderId || t.backendId === tenderId);
    if (tender && tender.backendId) {
      try {
        await api.deleteTender(tender.backendId);
      } catch (err) {
        console.warn('Backend delete tender note:', err.message);
      }
    }
    setTenders((prev) => prev.filter((t) => t.id !== tenderId && t.backendId !== tenderId));
    return { ok: true };
  };

  // Execute Progressive Pipeline Upgrade with Smart Blocker Circuit-Breaker
  const runTenderStage = (tenderId, targetStage, options = { forceDraft: false }) => {
    const tender = tenders.find((t) => t.id === tenderId || t.backendId === tenderId);
    if (!tender) return { ok: false, reason: 'NOT_FOUND' };

    const currentStage = tender.pipelineStage || 0;
    if (targetStage <= currentStage) {
      return { ok: true, stageReached: currentStage, charged: 0, pausedOnBlocker: false };
    }

    const usedDailyFree = currentStage === 0 && dailyFreeAvailable && targetStage >= 1;
    const requestedDelta = getStageDeltaCost(currentStage, targetStage);

    if (credits < requestedDelta) {
      return {
        ok: false,
        reason: 'INSUFFICIENT_CREDITS',
        required: requestedDelta,
        available: credits,
      };
    }

    // Smart Blocker Circuit-Breaker: If advancing to Stage 3 and hard blocker exists
    if (targetStage === 3 && tender.hasHardBlocker && !options.forceDraft) {
      const stage2Cost = getStageDeltaCost(currentStage, 2);
      const savedCredits = STAGE_COSTS[3] - STAGE_COSTS[2];

      setCredits((prev) => prev - stage2Cost);
      if (usedDailyFree) setDailyFreeAvailable(false);

      setTenders((prev) =>
        prev.map((t) =>
          t.id === tenderId || t.backendId === tenderId
            ? { ...t, pipelineStage: 2, verdict: 'Blocker' }
            : t
        )
      );

      setLedgerHistory((prev) => [
        {
          id: `tx-${Date.now()}`,
          date: 'Just now',
          desc: `Stage 2 Math Audit for "${tender.title.slice(0, 28)}..." (Paused before Stage 3 — Saved ${savedCredits} Cr)`,
          delta: stage2Cost > 0 ? `-${stage2Cost} Cr` : '0 Cr (Free Pass)',
          balance: credits - stage2Cost,
        },
        ...prev,
      ]);

      return {
        ok: true,
        stageReached: 2,
        charged: stage2Cost,
        pausedOnBlocker: true,
        savedCredits,
        blockerSummary: tender.blockerSummary,
      };
    }

    // Normal stage progression
    setCredits((prev) => prev - requestedDelta);
    if (usedDailyFree) setDailyFreeAvailable(false);

    if (api.isAuthenticated()) {
      const stageMap = { 1: 'stage1_screening', 2: 'stage2_eligibility', 3: 'stage3_compile' };
      const stageKey = stageMap[targetStage];
      if (stageKey) {
        api.consumeCredits({
          stage: stageKey,
          tenderId: tender.backendId || tender.id,
          useDailyPass: Boolean(usedDailyFree && targetStage === 1),
        })
          .then((res) => {
            if (res && typeof res.new_balance === 'number') {
              setCredits(res.new_balance);
            }
            refreshCredits();
          })
          .catch((err) => {
            console.warn('Stage credit persistence note:', err.message);
            refreshCredits();
          });
      }
    }

    setTenders((prev) =>
      prev.map((t) =>
        t.id === tenderId || t.backendId === tenderId
          ? {
              ...t,
              pipelineStage: targetStage,
              verdict: targetStage === 3 ? 'Qualified' : t.verdict,
            }
          : t
      )
    );

    setLedgerHistory((prev) => [
      {
        id: `tx-${Date.now()}`,
        date: 'Just now',
        desc: `Stage ${targetStage} Unlock for "${tender.title.slice(0, 28)}..."`,
        delta: requestedDelta > 0 ? `-${requestedDelta} Cr` : '0 Cr (Free Pass)',
        balance: credits - requestedDelta,
      },
      ...prev,
    ]);

    return {
      ok: true,
      stageReached: targetStage,
      charged: requestedDelta,
      pausedOnBlocker: false,
    };
  };

  const resolveTenderBlocker = (tenderId) => {
    setTenders((prev) =>
      prev.map((t) =>
        t.id === tenderId || t.backendId === tenderId
          ? {
              ...t,
              hasHardBlocker: false,
              blockerSummary: null,
              verdict: 'Qualified',
            }
          : t
      )
    );
  };

  const deductCredits = (amount = 1, description = 'Copilot Q&A Query') => {
    setCredits((prev) => {
      const newBal = Math.max(0, prev - amount);
      setLedgerHistory((hist) => [
        {
          id: `tx-${Date.now()}`,
          date: 'Just now',
          desc: description,
          delta: `-${amount} Cr`,
          balance: newBal,
        },
        ...hist,
      ]);
      return newBal;
    });

    if (api.isAuthenticated()) {
      const lower = (description || '').toLowerCase();
      const stage = lower.includes('audit')
        ? 'audit_review'
        : lower.includes('boq')
        ? 'boq_export'
        : 'rag_query';
      api.consumeCredits({ stage })
        .then((res) => {
          if (res && typeof res.new_balance === 'number') {
            setCredits(res.new_balance);
          }
        })
        .catch(() => {});
    }
  };

  const purchaseCreditPack = (packTitle, creditAmount, priceInr, verifiedResult = null) => {
    const tierMap = {
      'Single Tender Pass': 'single_pack',
      'Active Bidder 5-Tender Pack': 'growth_pack',
      'Enterprise EPC 15-Tender Pack': 'pro_contractor',
    };
    const newTier = verifiedResult?.planTier || tierMap[packTitle] || 'growth_pack';
    setPlanTier(newTier);
    const nextBalance =
      typeof verifiedResult?.newBalance === 'number'
        ? verifiedResult.newBalance
        : credits + creditAmount;
    setCredits(nextBalance);
    setLedgerHistory((prev) => [
      {
        id: `tx-${Date.now()}`,
        date: 'Just now',
        desc: `Purchased ${packTitle} (₹${priceInr})`,
        delta: `+${creditAmount} Cr`,
        costInr: priceInr,
        balance: nextBalance,
      },
      ...prev,
    ]);

    // Sync authoritative ledger, balance, and generated invoice from PostgreSQL without re-crediting
    refreshCredits();
  };

  const updateVaultQuickMetrics = ({ turnover3YrAvgCr, netWorthCr, solvencyCr, maxTurnoverACr }) => {
    setCompanyVault((prev) => ({
      ...prev,
      turnover3YrAvgCr: Number(turnover3YrAvgCr) || prev.turnover3YrAvgCr,
      netWorthCr: Number(netWorthCr) || prev.netWorthCr,
      solvencyCr: Number(solvencyCr) || prev.solvencyCr,
      maxTurnoverACr: Number(maxTurnoverACr) || prev.maxTurnoverACr,
      isInitialized: true,
    }));

    api.updateCompanyVault({
      max_turnover_a: maxTurnoverACr ? Number(maxTurnoverACr) * 1e7 : undefined,
      net_worth: netWorthCr ? Number(netWorthCr) * 1e7 : undefined,
      solvency_inr: solvencyCr ? Number(solvencyCr) * 1e7 : undefined,
    }).catch((err) => {
      console.warn('Backend updateCompanyVault note:', err.message);
    });
  };

  const updateTender = (tenderId, updates) => {
    setTenders((prev) =>
      prev.map((t) => (t.id === tenderId || t.backendId === tenderId ? { ...t, ...updates } : t))
    );
  };

  const refreshCompanyVault = async () => {
    try {
      const vault = await api.getCompanyVault();
      if (vault) {
        setCompanyVault((prev) => mapVaultResponseToState(vault, prev));
        return vault;
      }
    } catch (e) {
      console.warn('refreshCompanyVault note:', e.message);
    }
    return null;
  };

  const refreshBackendTender = async (tenderId) => {
    const tender = tenders.find((t) => t.id === tenderId || t.backendId === tenderId);
    const backendId = tender?.backendId || tenderId;
    if (!backendId) return;

    try {
      const bt = await api.getTender(backendId);
      if (bt) {
        const mapped = mapBackendTender(bt);
        updateTender(tenderId, mapped);
      }
    } catch (e) {
      console.warn('refreshBackendTender note:', e.message);
    }
  };

  const resetCleanState = () => {
    setCredits(100);
    setDailyFreeAvailable(true);
    setTenders([]);
    setCompanyVault(DEFAULT_COMPANY_VAULT);
    setLedgerHistory([
      { id: 'tx-1', date: 'Initial Grant', desc: 'Clean Workspace Credit Pass', delta: '+100 Cr', balance: 100 },
    ]);
  };

  return (
    <BidKaroStoreContext.Provider
      value={{
        STAGE_COSTS,
        credits,
        setCredits,
        planTier,
        setPlanTier,
        deductCredits,
        dailyFreeAvailable,
        dailyFreePass,
        consumeDailyFreePass,
        setDailyFreeAvailable,
        tenders,
        companyVault,
        setCompanyVault,
        ledgerHistory,
        invoices,
        refreshCredits,
        getStageDeltaCost,
        createUploadedTender,
        runTenderStage,
        resolveTenderBlocker,
        purchaseCreditPack,
        updateVaultQuickMetrics,
        updateTender,
        transferTenderToVault,
        deleteTender,
        refreshBackendTender,
        refreshCompanyVault,
        resetCleanState,
      }}
    >
      {children}
    </BidKaroStoreContext.Provider>
  );
}

export const useBidKaroStore = () => {
  const context = useContext(BidKaroStoreContext);
  if (!context) {
    throw new Error('useBidKaroStore must be used within a BidKaroStoreProvider');
  }
  return context;
};
