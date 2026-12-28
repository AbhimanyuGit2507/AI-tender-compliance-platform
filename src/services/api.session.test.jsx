import { afterEach, describe, expect, it, vi } from 'vitest';
import { api } from './api';

describe('sliding session', () => {
  afterEach(() => { vi.unstubAllGlobals(); api.clearAuth(); });

  it('stores the renewed token the API sends back', async () => {
    api.setToken('old-token');
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{}', {
      status: 200, headers: { 'content-type': 'application/json', 'X-Renewed-Token': 'new-token' } })));
    await api.request('/api/auth/me');
    expect(api.getToken()).toBe('new-token');
  });

  /** The answer to a request sent with the old session arrives after `meanwhile`. */
  const late = async (answer, meanwhile) => {
    api.setAuth('company-a', 'a');
    let reply;
    vi.stubGlobal('fetch', vi.fn(() => new Promise((r) => { reply = r; })));
    const asked = api.request('/api/tenders').catch((e) => e);
    meanwhile();
    reply(answer);
    await asked;
  };
  const renewed = () => new Response('{}', { status: 200, headers: { 'content-type': 'application/json', 'X-Renewed-Token': 'company-a-renewed' } });
  const refused = () => new Response(JSON.stringify({ detail: { code: 'session_expired' } }), { status: 401, headers: { 'content-type': 'application/json' } });

  it('does not sign a person in again when an answer arrives after they signed out', async () => {
    await late(renewed(), () => api.logout());
    expect(api.isAuthenticated()).toBe(false);
  });

  it('stays in the company just opened, whatever an earlier request answers', async () => {
    const signedOut = vi.fn();
    window.addEventListener('bidkaro:unauthorized', signedOut);
    await late(renewed(), () => api.setAuth('company-b', 'b'));
    expect(api.getToken()).toBe('company-b');
    await late(refused(), () => api.setAuth('company-b', 'b'));
    expect(api.getToken()).toBe('company-b');
    expect(signedOut).not.toHaveBeenCalled();
    window.removeEventListener('bidkaro:unauthorized', signedOut);
  });

  it('leaves the session another tab saved', async () => {
    await late(renewed(), () => localStorage.setItem('bidkaro_access_token', 'other-tab'));
    expect([api.getToken(), localStorage.getItem('bidkaro_access_token')]).toEqual(['company-a-renewed', 'other-tab']);
  });

  it('remembers that the session expired so the sign-in page can say so', async () => {
    api.setToken('old-token');
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(
      JSON.stringify({ detail: { code: 'token_expired', message: 'Your session expired.' } }),
      { status: 401, headers: { 'content-type': 'application/json' } })));
    await expect(api.request('/api/tenders')).rejects.toMatchObject({ code: 'token_expired' });
    expect(sessionStorage.getItem('bidbharo_session_expired')).toBe('1');
    sessionStorage.clear();
  });
});
