// Company, billing and settings server state (UX_SPEC §3.9–3.11). Extends src/data/hooks.js.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../services/api';
import { qk } from './hooks';
import { useCompanyChanged } from './verdict';

export const qkx = {
  letterhead: ['letterhead'],
  invoice: (no) => ['invoice', no],
};

/* ── Completed works ─────────────────────────────────── */
export function useSaveProject() {
  const invalidate = useCompanyChanged();
  return useMutation({
    mutationFn: ({ id, data }) => (id ? api.changeCompanyProject(id, data) : api.addCompanyProject(data)),
    onSettled: invalidate,
  });
}

export function useDeleteProject() {
  const invalidate = useCompanyChanged();
  return useMutation({ mutationFn: (id) => api.deleteCompanyProject(id), onSettled: invalidate });
}

/* ── Documents ───────────────────────────────────────── */
export function useUploadCompanyDoc() {
  const invalidate = useCompanyChanged();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ file, category, docType, replaceId, later }) => api.uploadCompanyDocument(file, category, docType, { replaceId, later }),
    onSettled: () => {
      invalidate();
      qc.invalidateQueries({ queryKey: qk.credits }); // daily document-read counter
    },
  });
}

export function useChangeDocKind() {
  const invalidate = useCompanyChanged();
  return useMutation({ mutationFn: ({ id, docType }) => api.changeCompanyDocumentKind(id, docType), onSettled: invalidate });
}

export function useDeleteCompanyDoc() {
  const invalidate = useCompanyChanged();
  return useMutation({ mutationFn: (id) => api.deleteCompanyDocument(id), onSettled: invalidate });
}

/* ── Letterhead ──────────────────────────────────────── */
export function useLetterhead() {
  return useQuery({ queryKey: qkx.letterhead, queryFn: () => api.getCompanyLetterhead() });
}

export function useSaveLetterhead() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (cfg) => api.updateCompanyLetterhead(cfg),
    onSuccess: (res) => {
      if (res?.letterhead) qc.setQueryData(qkx.letterhead, res.letterhead);
      qc.invalidateQueries({ queryKey: qk.vault });
    },
  });
}

export function useUploadLetterheadImage() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ file, position }) => api.uploadLetterheadImage(file, position),
    onSuccess: (res) => {
      // The upload endpoint saves the image into the stored config straight away.
      if (res?.letterhead) qc.setQueryData(qkx.letterhead, res.letterhead);
      qc.invalidateQueries({ queryKey: qk.vault });
    },
  });
}

/* ── Billing ─────────────────────────────────────────── */
export function useInvoice(invoiceNo) {
  return useQuery({
    queryKey: qkx.invoice(invoiceNo),
    queryFn: () => api.getTaxInvoiceDetails(invoiceNo),
    enabled: Boolean(invoiceNo),
    staleTime: Infinity,
  });
}
