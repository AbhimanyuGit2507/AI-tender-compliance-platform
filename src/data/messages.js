// Tender alerts, followed tenders and what each person is sent.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../services/api';
import { pk } from './phase2';

const IDEAS = ['alert-ideas'];
const WATCHES = ['tender-watches'];
const PREFS = ['message-prefs'];

export const useAlertIdeas = () => useQuery({ queryKey: IDEAS, queryFn: () => api.getAlertIdeas(), staleTime: 60_000, retry: false });
export const useAlertPreview = () => useMutation({ mutationFn: (filters) => api.previewAlert(filters) });

/** Create (no id) or change an alert. */
export function useSaveAlert() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...data }) => (id ? api.updateSavedSearch(id, data) : api.createSavedSearch(data)),
    onSuccess: () => [pk.searches, IDEAS].forEach((queryKey) => qc.invalidateQueries({ queryKey })),
  });
}

export const useWatches = () => useQuery({ queryKey: WATCHES, queryFn: () => api.listWatches(), staleTime: 60_000, retry: false });
export function useFollow() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ irn, on }) => (on ? api.followTender(irn) : api.unfollowTender(irn)),
    onSuccess: () => qc.invalidateQueries({ queryKey: WATCHES }),
  });
}

export const useMessagePrefs = () => useQuery({ queryKey: PREFS, queryFn: () => api.getMessagePrefs(), staleTime: 30_000, retry: false });
export function useUpdateMessagePrefs() {
  const qc = useQueryClient();
  return useMutation({ mutationFn: (patch) => api.updateMessagePrefs(patch), onSuccess: (data) => qc.setQueryData(PREFS, data) });
}
export function useRefreshMessagePrefs() {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: PREFS });
}
