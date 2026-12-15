// Company, billing and settings server state (UX_SPEC §3.9–3.11). Extends src/data/hooks.js.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../services/api';
import { qk } from './hooks';

export const qkx = {
  letterhead: ['letterhead'],
  emailPrefs: ['email-prefs'],
  invoice: (no) => ['invoice', no],
};

/** Invalidate everything a company change can affect. Uploads can fill vault facts too. */
function useInvalidateCompany() {
  const qc = useQueryClient();
  return () => Promise.all([
    qc.invalidateQueries({ queryKey: qk.vault }),
    qc.invalidateQueries({ queryKey: qk.companyDocs }),
  ]);
}

/* ── Completed works ─────────────────────────────────── */
export function useSaveProject() {
  const invalidate = useInvalidateCompany();
  return useMutation({
    // The API has no update endpoint: an edit adds the new version first, then removes the old one,
    // so a failure never loses the work.
    mutationFn: async ({ id, data }) => {
      const created = await api.addCompanyProject(data);
      if (id) await api.deleteCompanyProject(id);
      return created;
    },
    onSettled: invalidate,
  });
}

export function useDeleteProject() {
  const invalidate = useInvalidateCompany();
  return useMutation({ mutationFn: (id) => api.deleteCompanyProject(id), onSettled: invalidate });
}

/* ── Documents ───────────────────────────────────────── */
export function useUploadCompanyDoc() {
  const invalidate = useInvalidateCompany();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ file, category, docType, replaceId }) => {
      const doc = await api.uploadCompanyDocument(file, category, docType);
      if (replaceId) await api.deleteCompanyDocument(replaceId);
      return doc;
    },
    onSettled: () => {
      invalidate();
      qc.invalidateQueries({ queryKey: qk.credits }); // daily document-read counter
    },
  });
}

export function useDeleteCompanyDoc() {
  const invalidate = useInvalidateCompany();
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

/* ── Settings ────────────────────────────────────────── */
export function useEmailPrefs() {
  return useQuery({ queryKey: qkx.emailPrefs, queryFn: () => api.getEmailPreferences() });
}

export function useUpdateEmailPrefs() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (prefs) => api.updateEmailPreferences(prefs),
    onSuccess: (res) => {
      if (res?.preferences) qc.setQueryData(qkx.emailPrefs, (old) => ({ ...(old || {}), ...res.preferences }));
      else qc.invalidateQueries({ queryKey: qkx.emailPrefs });
    },
  });
}
