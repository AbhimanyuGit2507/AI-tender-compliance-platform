// Pure tender logic (no network, no storage) so it can be unit-tested.

export const BID_STAGES = [
  { id: 'new', label: 'New' },
  { id: 'reviewing', label: 'Reviewing' },
  { id: 'preparing', label: 'Preparing' },
  { id: 'submitted', label: 'Submitted' },
  { id: 'won', label: 'Won' },
  { id: 'lost', label: 'Lost' },
  { id: 'dropped', label: 'Dropped' },
  { id: 'cancelled', label: 'Cancelled' },
];
export const STAGE_LABEL = Object.fromEntries(BID_STAGES.map((s) => [s.id, s.label]));

export const DEFAULT_COSTS = { read: 15, eligibility: 25, bid_file: 60, question: 1, documents: 10 };

/** Normalise a tender from GET /api/tenders or /api/tenders/{id}. Never invents values. */
export function toTender(t) {
  if (!t) return null;
  const s = t.summary || {};
  const status = (t.status || 'pending').toLowerCase();
  const processing = ['pending', 'queued', 'processing'].includes(status);
  const failed = ['error', 'failed', 'invalid_document'].includes(status) || Boolean(s.is_invalid_doc) || Boolean(s.extraction_failed);
  const unlocked = Array.isArray(t.unlocked_stages)
    ? t.unlocked_stages
    : [
        !processing && !failed ? 'read' : null,
        (t.compliance_results || []).length ? 'eligibility' : null,
        (t.generated_documents || []).length ? 'bid_file' : null,
      ].filter(Boolean);
  return {
    id: t.id,
    title: t.title || 'Untitled tender',
    authority: t.authority || null,
    refNo: /\d/.test(t.reference_no || '') ? t.reference_no : null,
    closingAt: t.closing_at || null,
    value: t.estimated_value_inr ?? null,
    emd: t.emd_inr ?? null,
    pbgPercent: t.pbg_percent ?? null,
    contractYears: t.contract_period_years ?? null,
    evaluationType: t.evaluation_type || null,
    readiness: t.readiness_score ?? 0,
    status,
    processing,
    progress: t.progress || null, // live, while a file of this tender is being read
    readsAhead: t.reads_ahead || 0,
    failed,
    failureReason: s.error || s.reason || s.import_error || null,
    isInvalidDoc: Boolean(s.is_invalid_doc),
    verdict: s.eligibility_verdict || null,
    blockers: Array.isArray(s.disqualification_reasons) ? s.disqualification_reasons : [],
    stage: t.bid_stage || 'new',
    notes: t.notes || '',
    outcome: t.outcome || null,
    unlocked,
    stageBilling: t.stage_billing || null,
    portal: s.portal || null,
    sourceUrl: s.source_url || null,
    requirementsCount: t.requirements_count ?? (t.requirements || []).length,
    summary: s,
    documents: t.documents || [],
    requirements: t.requirements || [],
    generatedDocs: t.generated_documents || [],
    complianceResults: t.compliance_results || [],
    pageCount: t.page_count || null,
    createdAt: t.created_at || null,
  };
}

/** What the user should do next on a tender. */
export function nextAction(t) {
  if (!t) return null;
  if (t.processing) return { key: 'wait', label: 'Reading tender…' };
  if (t.failed) return { key: 'reupload', label: 'Upload again' };
  if (!t.unlocked.includes('eligibility')) return { key: 'eligibility', label: 'Check eligibility', costKey: 'eligibility' };
  if (!t.unlocked.includes('bid_file')) return { key: 'bid_file', label: 'Make bid file', costKey: 'bid_file' };
  return { key: 'download', label: 'Download bid file' };
}
