// Server state for the eligibility decision, corrigendum changes and company details waiting for a yes.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../services/api';
import { qk } from './hooks';

const pendingKey = ['company-pending'];

/** The check is worked out from the company papers on every read, so any company change makes it out of date. */
export function useCompanyChanged() {
  const qc = useQueryClient();
  return () => Promise.all([
    qc.invalidateQueries({ queryKey: qk.vault }),
    qc.invalidateQueries({ queryKey: qk.companyDocs }),
    qc.invalidateQueries({ queryKey: pendingKey }),
    qc.invalidateQueries({ queryKey: qk.papersFor }),
    qc.invalidateQueries({ queryKey: ['compliance'] }),
  ]);
}

/* ── Details read from papers, waiting for a yes ─────── */
export function usePendingFacts() {
  return useQuery({ queryKey: pendingKey, queryFn: () => api.listPendingFacts() });
}

export function useConfirmFact() {
  const changed = useCompanyChanged();
  return useMutation({ mutationFn: ({ id, fields }) => api.confirmPendingFact(id, fields), onSettled: changed });
}

export function useConfirmFacts() {
  const changed = useCompanyChanged();
  return useMutation({ mutationFn: (ids) => api.confirmPendingFacts(ids), onSettled: changed });
}

export function useRejectFact() {
  const changed = useCompanyChanged();
  return useMutation({ mutationFn: (id) => api.rejectPendingFact(id), onSettled: changed });
}

/* ── Licences and certificates ───────────────────────── */
export function useAddCertificate() {
  const changed = useCompanyChanged();
  return useMutation({ mutationFn: (data) => api.addCompanyCertificate(data), onSettled: changed });
}

export function useDeleteCertificate() {
  const changed = useCompanyChanged();
  return useMutation({ mutationFn: (id) => api.deleteCompanyCertificate(id), onSettled: changed });
}

/* ── One tender's decision ───────────────────────────── */
function useTenderChanged(id) {
  const qc = useQueryClient();
  return () => Promise.all([
    qc.invalidateQueries({ queryKey: qk.compliance(id) }),
    qc.invalidateQueries({ queryKey: qk.corrigenda(id) }),
    qc.invalidateQueries({ queryKey: qk.tender(id) }),
    qc.invalidateQueries({ queryKey: qk.tenders }),
    qc.invalidateQueries({ queryKey: qk.generated(id) }), // the bid file names the dates and amounts that changed
    qc.invalidateQueries({ queryKey: ['instrument-summary'] }),
    qc.invalidateQueries({ queryKey: ['instruments'] }), // a cancelled tender makes its EMD due back
  ]);
}

/** answer: 'meets' | 'does_not_meet' | 'clear' */
export function useAnswerCondition(id) {
  const changed = useTenderChanged(id);
  return useMutation({ mutationFn: ({ requirementId, answer }) => api.answerCondition(id, requirementId, answer), onSuccess: changed });
}

export function useWhatIf(id) {
  return useMutation({ mutationFn: (numbers) => api.whatIfEligibility(id, numbers) });
}

export function useApplyCorrigendum(id) {
  const changed = useTenderChanged(id);
  return useMutation({ mutationFn: (body) => api.applyCorrigendum(id, body), onSettled: changed });
}
