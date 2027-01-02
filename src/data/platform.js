// Companies, team, consultant desk, EMD recovery, verdict feedback and award data.
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../services/api';
import { useAuth } from '../context/AuthContext';
import { invalidateBilling } from './hooks';
import { pk } from './phase2';

export const plk = {
  workspaces: ['workspaces'],
  desk: ['desk'],
  members: ['team-members'],
  timeline: (id) => ['instrument-timeline', id],
  feedback: (tenderId) => ['verdict-feedback', tenderId],
  awards: (groupBy, state) => ['market-intel', groupBy, state],
  accuracy: ['verdict-accuracy'],
};

const send = (method, path, body) => api.request(path, { method, ...(body ? { body: JSON.stringify(body) } : {}) });

// What to offer; the server decides what is allowed.
export const canManage = (user) => !['member', 'viewer'].includes(user?.workspace_role);
export const canEdit = (user) => user?.workspace_role !== 'viewer';
/** { edit, manage }: a member may edit but not delete or buy, a viewer only reads. The same rule as _enforce_role in backend/app/core/security.py. */
export function useCan() {
  const { user } = useAuth();
  return { edit: canEdit(user), manage: canManage(user) };
}
export const ROLE = {
  owner: { label: 'Owner', what: 'Everything, including moving credits between companies.' },
  admin: { label: 'Admin', what: 'Buys credits, invites and removes people, deletes.' },
  member: { label: 'Member', what: 'Works on tenders and spends credits. Can’t buy, invite or delete.' },
  viewer: { label: 'Viewer', what: 'Sees everything, changes nothing.' },
};

function useAction(fn, keys = []) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: fn, onSuccess: () => keys.forEach((queryKey) => qc.invalidateQueries({ queryKey })) });
}

/* ── Companies ──────────────────────────────────────── */
export function useWorkspaces() {
  return useQuery({ queryKey: plk.workspaces, queryFn: () => api.request('/api/workspaces'), staleTime: 60_000, retry: false });
}

/** Use the session for another company. A full page load, so nothing of the previous company stays in memory. */
export function enterCompany(session, path = '/today') {
  api.setAuth(session.access_token, session.tenant_id);
  window.location.assign(path);
}

export function useSwitchCompany() {
  return useMutation({
    mutationFn: ({ tenantId }) => send('POST', `/api/workspaces/${tenantId}/switch`),
    onSuccess: (session, { path }) => enterCompany(session, path),
  });
}
export const useAddCompany = () => useAction((name) => send('POST', '/api/workspaces', { name }), [plk.workspaces, plk.desk]);

export function useTransferCredits() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body) => send('POST', '/api/workspaces/transfer', body),
    onSuccess: () => {
      invalidateBilling(qc);
      [plk.workspaces, plk.desk].forEach((queryKey) => qc.invalidateQueries({ queryKey }));
    },
  });
}

export function useDesk() {
  return useQuery({ queryKey: plk.desk, queryFn: () => api.request('/api/workspaces/desk'), retry: false });
}

/* ── Team ───────────────────────────────────────────── */
export function useTeam() {
  return useQuery({ queryKey: plk.members, queryFn: () => api.request('/api/team/members'), retry: false });
}
export const useInvite = () => useAction((body) => send('POST', '/api/team/invites', body), [plk.members]);
export const useResendInvite = () => useAction((id) => send('POST', `/api/team/invites/${id}/resend`), [plk.members]);
export const useRevokeInvite = () => useAction((id) => send('DELETE', `/api/team/invites/${id}`), [plk.members]);
export const useChangeRole = () => useAction(({ id, role }) => send('PATCH', `/api/team/members/${id}`, { role }), [plk.members]);
export const useRemoveMember = () => useAction((id) => send('DELETE', `/api/team/members/${id}`), [plk.members]);
export function useLeaveCompany() {
  return useMutation({ mutationFn: () => send('POST', '/api/team/leave'), onSuccess: (session) => enterCompany(session) });
}
export function useInvitePreview(token) {
  return useQuery({
    queryKey: ['invite', token],
    queryFn: () => send('POST', '/api/team/invites/preview', { token }),
    enabled: Boolean(token),
    retry: false,
  });
}
export function useAcceptInvite() {
  return useMutation({
    mutationFn: (token) => send('POST', '/api/team/invites/accept', { token }),
    onSuccess: (session) => enterCompany(session),
  });
}

/* ── EMD recovery ───────────────────────────────────── */
export const LETTER = {
  first_request: 'Refund request',
  reminder: 'Reminder',
  escalation: 'Escalation to head of office',
  bg_return: 'Guarantee return request',
};
export function useInstrumentTimeline(id) {
  return useQuery({ queryKey: plk.timeline(id), queryFn: () => api.request(`/api/instruments/${id}/timeline`), retry: false });
}
export function useMakeLetter() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: async ({ id, letter }) => {
      const res = await send('POST', `/api/instruments/${id}/letter`, { letter });
      const name = /filename="([^"]+)"/.exec(res.headers.get('content-disposition') || '')?.[1] || `${letter}.docx`;
      const url = URL.createObjectURL(await res.blob());
      const a = Object.assign(document.createElement('a'), { href: url, download: name });
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 10_000);
      return name;
    },
    onSuccess: (_r, { id }) => {
      [plk.timeline(id), ['instruments'], pk.instrumentSummary].forEach((queryKey) => qc.invalidateQueries({ queryKey }));
    },
  });
}

/* ── Was our verdict right? ─────────────────────────── */
export function useVerdictFeedback(tenderId) {
  return useQuery({
    queryKey: plk.feedback(tenderId),
    queryFn: () => api.request(`/api/tenders/${tenderId}/verdict-feedback`),
    enabled: Boolean(tenderId),
    retry: false,
  });
}
export const useSaveVerdictFeedback = (tenderId) =>
  useAction((body) => send('PUT', `/api/tenders/${tenderId}/verdict-feedback`, body), [plk.feedback(tenderId)]);
export function useVerdictAccuracy() {
  return useQuery({ queryKey: plk.accuracy, queryFn: () => api.request('/api/admin/verdict-accuracy'), retry: false });
}

/* ── Award data ─────────────────────────────────────── */
export function useAwards(groupBy, state) {
  return useQuery({
    queryKey: plk.awards(groupBy, state),
    queryFn: () => api.getMarketIntelAwards(groupBy, state),
    staleTime: 5 * 60_000,
  });
}
