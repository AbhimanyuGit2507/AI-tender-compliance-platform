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
