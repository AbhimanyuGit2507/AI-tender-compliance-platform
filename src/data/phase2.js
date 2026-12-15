// Saved searches, EMD/BG ledger and notifications. Contract: docs/audit-2026-12/BACKEND_CHANGES.md "Phase 2 contract".
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../services/api';

export const pk = {
  searches: ['saved-searches'],
  instruments: (params) => ['instruments', params || {}],
  instrumentSummary: ['instrument-summary'],
  notifications: ['notifications'],
};

/* ── Saved searches ─────────────────────────────────── */
export function useSavedSearches() {
  return useQuery({ queryKey: pk.searches, queryFn: () => api.listSavedSearches(), staleTime: 60_000, retry: false });
}

function useInvalidate(keys) {
  const qc = useQueryClient();
  return () => keys.forEach((k) => qc.invalidateQueries({ queryKey: k }));
}

export function useSaveSearch() {
  const done = useInvalidate([pk.searches]);
  return useMutation({ mutationFn: (data) => api.createSavedSearch(data), onSuccess: done });
}
export function useUpdateSearch() {
  const done = useInvalidate([pk.searches]);
  return useMutation({ mutationFn: ({ id, patch }) => api.updateSavedSearch(id, patch), onSuccess: done });
}
export function useDeleteSearch() {
  const done = useInvalidate([pk.searches]);
  return useMutation({ mutationFn: (id) => api.deleteSavedSearch(id), onSuccess: done });
}

/* ── EMD & guarantees ───────────────────────────────── */
export const INSTRUMENT_KINDS = [
  { id: 'emd', label: 'EMD', long: 'Earnest money deposit' },
  { id: 'bg', label: 'Bank guarantee', long: 'Bank guarantee given as bid security' },
  { id: 'pbg', label: 'Performance guarantee', long: 'Performance bank guarantee after award' },
  { id: 'bsd', label: 'Bid security declaration', long: 'Declaration in place of EMD' },
];
export const INSTRUMENT_MODES = [
  { id: 'online', label: 'Paid online' },
  { id: 'dd', label: 'Demand draft' },
  { id: 'bg', label: 'Bank guarantee' },
  { id: 'fdr', label: 'Fixed deposit (FDR)' },
  { id: 'exempt', label: 'Exempt (MSE / startup)' },
];
export const INSTRUMENT_STATUS = [
  { id: 'active', label: 'With the department', tone: 'navy' },
  { id: 'refund_due', label: 'Refund due', tone: 'warn' },
  { id: 'refunded', label: 'Refunded', tone: 'pass' },
  { id: 'released', label: 'Released', tone: 'pass' },
  { id: 'forfeited', label: 'Forfeited', tone: 'fail' },
];
export const kindLabel = (id) => INSTRUMENT_KINDS.find((k) => k.id === id)?.label || id;
export const statusOf = (id) => INSTRUMENT_STATUS.find((s) => s.id === id) || INSTRUMENT_STATUS[0];

export function useInstruments(params) {
  return useQuery({ queryKey: pk.instruments(params), queryFn: () => api.listInstruments(params), retry: false });
}
export function useInstrumentSummary(enabled = true) {
  return useQuery({ queryKey: pk.instrumentSummary, queryFn: () => api.getInstrumentSummary(), enabled, retry: false, staleTime: 60_000 });
}

function useInstrumentMutation(fn) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['instruments'] });
      qc.invalidateQueries({ queryKey: pk.instrumentSummary });
    },
  });
}
export const useCreateInstrument = () => useInstrumentMutation((data) => api.createInstrument(data));
export const useUpdateInstrument = () => useInstrumentMutation(({ id, patch }) => api.updateInstrument(id, patch));
export const useDeleteInstrument = () => useInstrumentMutation((id) => api.deleteInstrument(id));

/* ── Notifications ──────────────────────────────────── */
export function useNotifications() {
  return useQuery({
    queryKey: pk.notifications,
    queryFn: () => api.listNotifications(),
    refetchInterval: 5 * 60_000,
    retry: false,
  });
}
export function useMarkRead() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ids) => api.markNotificationsRead(ids),
    onSuccess: () => qc.invalidateQueries({ queryKey: pk.notifications }),
  });
}
