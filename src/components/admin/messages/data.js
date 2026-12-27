// Admin > Messages. API: backend/app/api/admin_messages.py
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../../../services/api';

const ROOT = 'admin-messages';
export const useAdminMessages = (path, options) => useQuery({ queryKey: [ROOT, path], queryFn: () => api.adminMessages(path), staleTime: 10_000, retry: false, ...options });

/** Send a change, then reload everything on this tab. `mutate({ path, method, body })` */
export function useAdminChange() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ path, method = 'POST', body }) => api.adminMessages(path, method, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: [ROOT] }),
  });
}

export const useReload = () => {
  const qc = useQueryClient();
  return () => qc.invalidateQueries({ queryKey: [ROOT] });
};

export const pct = (part, whole) => (whole ? `${Math.round((100 * part) / whole)}%` : '–');
export const when = (iso) => (iso ? new Date(iso).toLocaleString('en-IN', { day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit', timeZone: 'Asia/Kolkata' }) : '');
