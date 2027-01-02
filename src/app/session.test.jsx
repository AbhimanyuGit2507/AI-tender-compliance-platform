import { act, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { RequireAuth } from '../App';
import { AuthProvider, useAuth } from '../context/AuthContext';
import { api } from '../services/api';
import { FreshCache } from './FreshCache';

const me = (who) => ({ user_id: who, tenant_id: `co-${who}`, email: `${who}@x.in` });
let qc;

beforeEach(() => {
  localStorage.setItem('token-under-test', '1');
  vi.spyOn(api, 'isAuthenticated').mockImplementation(() => Boolean(localStorage.getItem('token-under-test')));
  vi.spyOn(api, 'clearAuth').mockImplementation(() => localStorage.removeItem('token-under-test'));
  vi.spyOn(api, 'logout').mockImplementation(() => localStorage.removeItem('token-under-test'));
  qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
});
afterEach(() => { vi.restoreAllMocks(); vi.useRealTimers(); localStorage.clear(); });

function Page({ load }) {
  const { user, logout, refreshUser } = useAuth();
  const q = useQuery({ queryKey: ['tenders'], queryFn: load });
  return <><p>{user?.email}</p><p>{q.data}</p><button type="button" onClick={logout}>out</button><button type="button" onClick={refreshUser}>refresh</button></>;
}
const show = (load = async () => 'x') => render(
  <QueryClientProvider client={qc}><AuthProvider><FreshCache /><MemoryRouter initialEntries={['/today']}><Routes>
    <Route path="/today" element={<RequireAuth><Page load={load} /></RequireAuth>} />
    <Route path="/login" element={<p>Sign in page</p>} />
  </Routes></MemoryRouter></AuthProvider></QueryClientProvider>,
);

it('forgets everything one user has loaded when they sign out', async () => {
  vi.spyOn(api, 'getMe').mockResolvedValue(me('a'));
  show(async () => 'Road of A');
  await screen.findByText('Road of A');
  await userEvent.click(screen.getByText('out'));
  await screen.findByText('Sign in page');
  expect(qc.getQueryCache().getAll()).toHaveLength(0);
});

it('forgets it when the session runs out', async () => {
  vi.spyOn(api, 'getMe').mockResolvedValue(me('a'));
  show(async () => 'Road of A');
  await screen.findByText('Road of A');
  act(() => { api.clearAuth(); window.dispatchEvent(new CustomEvent('bidkaro:unauthorized')); });
  await screen.findByText('Sign in page');
  expect(qc.getQueryCache().getAll()).toHaveLength(0);
});

it('loads the page again when another account takes over', async () => {
  const who = vi.spyOn(api, 'getMe').mockResolvedValue(me('a'));
  const load = vi.fn().mockResolvedValueOnce('Road of A').mockResolvedValue('Road of B');
  show(load);
  await screen.findByText('Road of A');
  who.mockResolvedValue(me('b'));
  await userEvent.click(screen.getByText('refresh'));
  await screen.findByText('Road of B');
  expect(screen.queryByText('Road of A')).toBeNull();
});

it('keeps the session and says so when the server cannot be reached, and comes back by itself', async () => {
  const who = vi.spyOn(api, 'getMe').mockRejectedValue(Object.assign(new Error('down'), { status: 503 }));
  show();
  expect(await screen.findByText('We can’t reach the server.')).toBeInTheDocument();
  expect(screen.queryByText('Sign in page')).toBeNull();
  expect(api.clearAuth).not.toHaveBeenCalled();
  await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
  await waitFor(() => expect(who).toHaveBeenCalledTimes(2));
  who.mockResolvedValue(me('a'));
  act(() => { window.dispatchEvent(new Event('online')); });
  expect(await screen.findByText('a@x.in')).toBeInTheDocument();
});

it('asks again after a while without a press', async () => {
  vi.useFakeTimers();
  const who = vi.spyOn(api, 'getMe').mockRejectedValue(Object.assign(new Error('down'), { status: 0 }));
  show();
  await act(() => vi.advanceTimersByTimeAsync(0));
  expect(who).toHaveBeenCalledTimes(1);
  await act(() => vi.advanceTimersByTimeAsync(31_000));
  expect(who).toHaveBeenCalledTimes(3);
});
