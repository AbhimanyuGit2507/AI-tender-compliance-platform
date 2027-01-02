// Server state for the app. The server is the source of truth (UX_SPEC §1, §6).
import { useEffect, useRef } from 'react';
import { useInfiniteQuery, useIsMutating, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../services/api';

export const qk = {
  tenders: ['tenders'],
  tender: (id) => ['tender', id],
  compliance: (id) => ['compliance', id],
  boq: (id) => ['boq', id],
  corrigenda: (id) => ['corrigenda', id],
  generated: (id) => ['generated', id],
  vault: ['vault'],
  companyDocs: ['company-docs'],
  papersFor: ['company-papers-for'],
  credits: ['credits'],
  wallet: ['wallet'],
  ledger: (page) => (page ? ['ledger', page] : ['ledger']),
  plans: ['plans'],
  feed: (filters) => ['feed', filters],
};

/** Anything that can charge, refund or top up credits changes the balance and the ledger. */
export function invalidateBilling(qc) {
  qc.invalidateQueries({ queryKey: qk.credits });
  qc.invalidateQueries({ queryKey: qk.ledger() });
  qc.invalidateQueries({ queryKey: qk.wallet });
}

export { BID_STAGES, STAGE_LABEL, DEFAULT_COSTS, LANGUAGE_COSTS, toTender, nextAction } from './tender';
import { DEFAULT_COSTS, LANGUAGE_COSTS, toTender } from './tender';

/* ── Tenders ─────────────────────────────────────────── */
export function useTenders() {
  return useQuery({
    queryKey: qk.tenders,
    queryFn: async () => (await api.listTenders()).map(toTender),
    refetchInterval: (q) => (q.state.data?.some((t) => t.processing) ? 5000 : false),
  });
}

const isBeingRead = (d) => ['queued', 'processing'].includes(d.status);

const makeKey = (stage, id) => ['make', stage, id];

/** True while this browser tab waits for a paid stage of the tender, from whichever page it was started. */
export const useIsMaking = (id, stage) => useIsMutating({ mutationKey: makeKey(stage, id) }) > 0;

/**
 * Whether a paid stage ('eligibility' | 'bid_file') is being made, and its live progress. The server is asked too:
 * after a reload, or when a colleague started it, only the server knows.
 */
export function useMaking(id, stage) {
  const qc = useQueryClient();
  const here = useIsMaking(id, stage);
  const work = useQuery({
    queryKey: ['work', id],
    queryFn: () => api.getTenderWork(id),
    enabled: Boolean(id),
    refetchInterval: (q) => (here || q.state.data?.[stage] ? 2000 : false),
    gcTime: 0,
    retry: false,
  });
  const live = work.data?.[stage] || null;
  const running = here || Boolean(live);
  const before = useRef({ here, running });
  const { refetch } = work;
  useEffect(() => {
    const last = before.current;
    before.current = { here, running };
    if (last.here && !here) refetch(); // finished or failed just now: what the server said before is old
    if (!last.running || running) return;
    [qk.tender(id), qk.tenders, qk.compliance(id), qk.generated(id)].forEach((queryKey) => qc.invalidateQueries({ queryKey }));
    invalidateBilling(qc);
  }, [qc, id, here, running, refetch]);
  return { running, live };
}

/** Read the stored files again after a read that failed. */
export function useReadAgain(id) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (language) => api.readTenderAgain(id, language),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk.tender(id) });
      qc.invalidateQueries({ queryKey: qk.tenders });
    },
    onSettled: () => invalidateBilling(qc),
  });
}

export function useTender(id) {
  return useQuery({
    queryKey: qk.tender(id),
    queryFn: async () => toTender(await api.getTender(id)),
    enabled: Boolean(id),
    refetchInterval: (q) => (q.state.data?.processing || q.state.data?.progress || q.state.data?.documents.some(isBeingRead) ? 3000 : false),
  });
}

/** A file that was read may have brought BOQ lines, changes or conditions: what the page loaded before that is out of date. */
export function useRefreshAfterReading(t) {
  const qc = useQueryClient();
  const id = t?.id;
  const read = t && t.documents.filter((d) => !isBeingRead(d)).map((d) => `${d.id}:${d.status}`).sort().join();
  const before = useRef({});
  useEffect(() => {
    const last = before.current;
    before.current = { id, read };
    if (!id || last.id !== id || last.read === read) return;
    [qk.corrigenda(id), qk.boq(id), qk.compliance(id), qk.generated(id), qk.tenders].forEach((queryKey) => qc.invalidateQueries({ queryKey }));
    invalidateBilling(qc); // a read that failed gave its credits back
  }, [qc, id, read]);
}

export function useUploadTender() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ files, title, language, signal }) => api.uploadTender(files, title, language, signal),
    onSettled: () => { // after a cancel too: the tender may have arrived before it
      qc.invalidateQueries({ queryKey: qk.tenders });
      invalidateBilling(qc);
    },
  });
}

/** The answer about the notice's language: { action: 'add' | 'switch' | 'decline', language? }. The server decides the charge. */
export function useTenderLanguage(id) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ action, language }) => api.setTenderLanguage(id, action, language),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk.tender(id) });
      qc.invalidateQueries({ queryKey: qk.tenders });
    },
    onSettled: () => invalidateBilling(qc),
  });
}

export function useUpdateTender() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, patch }) => api.updateTender(id, patch),
    onMutate: async ({ id, patch }) => {
      await qc.cancelQueries({ queryKey: qk.tenders });
      const prev = qc.getQueryData(qk.tenders);
      if (prev && patch.bid_stage) {
        qc.setQueryData(qk.tenders, prev.map((t) => (t.id === id ? { ...t, stage: patch.bid_stage } : t)));
      }
      return { prev };
    },
    onError: (_e, _v, ctx) => ctx?.prev && qc.setQueryData(qk.tenders, ctx.prev),
    onSettled: (_d, _e, { id }) => {
      qc.invalidateQueries({ queryKey: qk.tenders });
      qc.invalidateQueries({ queryKey: qk.tender(id) });
      // Lost/dropped moves the tender's EMD to "refund due" on the server.
      qc.invalidateQueries({ queryKey: ['instruments'] });
      qc.invalidateQueries({ queryKey: ['instrument-summary'] });
    },
  });
}

export function useDeleteTender() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id) => api.deleteTender(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk.tenders });
      invalidateBilling(qc); // deleted before it was read: the read is refunded
    },
  });
}

export function useAddTenderDocuments(id) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ files, category }) => api.addTenderDocuments(id, files, category),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk.tender(id) });
      qc.invalidateQueries({ queryKey: qk.boq(id) });
      qc.invalidateQueries({ queryKey: qk.corrigenda(id) });
    },
    onSettled: () => invalidateBilling(qc), // re-reading is a read: free if already paid
  });
}

/* ── Tender sub-resources ────────────────────────────── */
export function useCompliance(id, enabled = true) {
  return useQuery({
    queryKey: qk.compliance(id),
    queryFn: () => api.getComplianceMatrix(id),
    enabled: Boolean(id) && enabled,
  });
}

export function useRunEligibility(id) {
  const qc = useQueryClient();
  return useMutation({
    mutationKey: makeKey('eligibility', id),
    mutationFn: (withoutPapers) => api.runComplianceCheck(id, withoutPapers === true),
    onError: (e) => e.code === 'no_company_papers' && qc.invalidateQueries({ queryKey: qk.papersFor }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk.compliance(id) });
      qc.invalidateQueries({ queryKey: qk.tender(id) });
      qc.invalidateQueries({ queryKey: qk.tenders });
    },
    onSettled: () => invalidateBilling(qc),
  });
}

/** Whether the company details hold what a paid stage works from: { eligibility: { ready, missing, waiting }, bid_file: … }. */
export function usePapersFor() {
  return useQuery({ queryKey: qk.papersFor, queryFn: () => api.request('/api/company/papers-for-stages') });
}

/** Free: search every page for the facts a tender read earlier still lacks. */
export function useLookAgain(id) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.request(`/api/tenders/${id}/look-again`, { method: 'POST' }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk.tender(id) });
      qc.invalidateQueries({ queryKey: qk.tenders });
    },
  });
}

export function useBOQ(id) {
  return useQuery({ queryKey: qk.boq(id), queryFn: () => api.getBOQ(id), enabled: Boolean(id) });
}

export function useCorrigenda(id) {
  return useQuery({ queryKey: qk.corrigenda(id), queryFn: () => api.getCorrigenda(id), enabled: Boolean(id) });
}

export function useGeneratedDocs(id, enabled = true) {
  return useQuery({
    queryKey: qk.generated(id),
    queryFn: () => api.listGeneratedDocuments(id),
    enabled: Boolean(id) && enabled,
  });
}

export function useCompileBid(id) {
  const qc = useQueryClient();
  return useMutation({
    mutationKey: makeKey('bid_file', id),
    mutationFn: (withoutPapers) => api.compileBid(id, 'all', {}, withoutPapers === true),
    onError: (e) => e.code === 'no_company_papers' && qc.invalidateQueries({ queryKey: qk.papersFor }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: qk.generated(id) });
      qc.invalidateQueries({ queryKey: qk.tender(id) });
      qc.invalidateQueries({ queryKey: qk.tenders });
    },
    onSettled: () => invalidateBilling(qc),
  });
}

export function useFinalCheck(id) {
  return useMutation({ mutationFn: () => api.runFinalAudit(id) });
}

/* ── Company ─────────────────────────────────────────── */
export function useVault() {
  return useQuery({ queryKey: qk.vault, queryFn: () => api.getCompanyVault() });
}

export function useUpdateVault() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data) => api.updateCompanyVault(data),
    onSuccess: () => {
      // The name is shown in the top bar and on the company list; the rest is worked out from these details.
      [qk.vault, ['compliance'], qk.papersFor, ['company-pending'], ['workspaces'], ['desk'], ['alert-ideas']]
        .forEach((queryKey) => qc.invalidateQueries({ queryKey }));
    },
  });
}

export function useCompanyDocuments() {
  return useQuery({
    queryKey: qk.companyDocs,
    queryFn: () => api.listCompanyDocuments(),
    refetchInterval: (q) => (Array.isArray(q.state.data) && q.state.data.some((d) => d.analysis_status === 'processing') ? 3000 : false),
  });
}

/* ── Credits & plans ─────────────────────────────────── */
export function useCredits({ enabled = true } = {}) {
  return useQuery({
    queryKey: qk.credits,
    enabled,
    queryFn: async () => {
      const c = await api.getCredits();
      const balance = c?.available_credits ?? c?.credit_balance ?? 0;
      return {
        balance,
        planTier: c?.plan_tier || null,
        costs: { ...DEFAULT_COSTS, ...(c?.costs || {}) },
        languageCosts: { ...LANGUAGE_COSTS, ...(c?.language_costs || {}) },
        dailyFreeAvailable: Boolean(c?.daily_free_available),
        docReadsUsed: c?.company_doc_reads_used ?? null,
        docReadsLimit: c?.company_doc_reads_limit ?? null,
        expiresAt: c?.expires_at || null,
        expiringCredits: c?.expiring_credits || 0,
        annualPassUntil: c?.annual_pass?.active ? c.annual_pass.expires_at : null,
        creditsOwed: c?.credits_owed || 0,
        welcomeWaiting: c?.welcome_credits_waiting || 0,
      };
    },
    staleTime: 30_000,
  });
}

export function useWallet() {
  return useQuery({ queryKey: qk.wallet, queryFn: () => api.getCompanyCredits() });
}

export function useLedger(page) {
  return useQuery({ queryKey: qk.ledger(page), queryFn: () => api.getLedger(page), placeholderData: (prev) => prev });
}

/** Credit packs; with `languages`, the packs for tenders in Indian languages too. */
export function usePlans({ languages = false } = {}) {
  return useQuery({ queryKey: languages ? [...qk.plans, 'languages'] : qk.plans, queryFn: () => api.listPlans(languages), staleTime: 300_000 });
}

/* ── Discovery feed ──────────────────────────────────── */
export function useDiscoveryFeed(filters) {
  return useInfiniteQuery({
    queryKey: qk.feed(filters),
    queryFn: ({ pageParam }) => api.getDiscoveryFeed({ ...filters, page: pageParam }),
    initialPageParam: 1,
    getNextPageParam: (last) => (last?.has_more ? last.page + 1 : undefined),
    staleTime: 120_000,
    retry: (count, err) => err?.status !== 503 && count < 1,
  });
}

export function useListing(irn) {
  return useQuery({
    queryKey: ['listing', irn],
    queryFn: () => api.getDiscoveryTender(irn),
    refetchInterval: (q) => (q.state.data?.documents_analysing ? 5000 : false),
    retry: (count, err) => ![404, 429, 503].includes(err?.status) && count < 1,
  });
}

export function useUnlockedTenders() {
  return useQuery({ queryKey: ['unlocked-tenders'], queryFn: () => api.listUnlockedTenders() });
}

export function useDownloadTenderFile(irn) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ docId, filename, partial = false }) => api.downloadTenderFile(irn, docId, filename, partial),
    onSettled: () => {
      qc.invalidateQueries({ queryKey: ['listing', irn] });
      qc.invalidateQueries({ queryKey: ['unlocked-tenders'] });
      invalidateBilling(qc);
    },
  });
}

export function useImportTender() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (irn) => api.importDiscoveryTender(irn),
    onSuccess: (res, irn) => {
      qc.invalidateQueries({ queryKey: ['listing', irn] });
      qc.invalidateQueries({ queryKey: qk.tenders });
      qc.invalidateQueries({ queryKey: qk.tender(res?.tender_id) }); // a failed import is repeated into the same tender
    },
    onSettled: () => invalidateBilling(qc),
  });
}
