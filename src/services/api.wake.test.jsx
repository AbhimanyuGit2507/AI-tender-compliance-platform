import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from './api';

const json = (status, body = {}) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });

describe('a sleeping or restarting API', () => {
  beforeEach(() => { api.wakeRetryDelays = [1, 1, 1]; });
  afterEach(() => { api.wakeRetryDelays = []; vi.unstubAllGlobals(); });

  it('retries a GET after a network error, then succeeds', async () => {
    const fetchMock = vi.fn()
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce(json(503))
      .mockResolvedValueOnce(json(200, { ok: 1 }));
    vi.stubGlobal('fetch', fetchMock);
    const events = [];
    window.addEventListener('bidbharo:server-waking', (e) => events.push(e.detail.waking));
    expect(await api.request('/api/ping')).toEqual({ ok: 1 });
    expect(fetchMock).toHaveBeenCalledTimes(3);
    expect(events).toEqual([true, false]);
  });

  it('does not retry or announce waking when the API itself explains the 503', async () => {
    const fetchMock = vi.fn().mockImplementation(async () => json(503, { detail: { code: 'feed_not_connected', message: 'The tender feed is not connected.' } }));
    vi.stubGlobal('fetch', fetchMock);
    const seen = vi.fn();
    window.addEventListener('bidbharo:server-waking', seen);
    await expect(api.request('/api/discovery/feed')).rejects.toMatchObject({ status: 503 });
    window.removeEventListener('bidbharo:server-waking', seen);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(seen).not.toHaveBeenCalled();
  });

  it('never retries a POST (it could be charged twice)', async () => {
    const fetchMock = vi.fn().mockResolvedValue(json(502));
    vi.stubGlobal('fetch', fetchMock);
    await expect(api.request('/api/pay', { method: 'POST', body: '{}' })).rejects.toBeTruthy();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('gives up after the last delay with a network error', async () => {
    const fetchMock = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'));
    vi.stubGlobal('fetch', fetchMock);
    await expect(api.request('/api/ping')).rejects.toMatchObject({ code: 'network_error' });
    expect(fetchMock).toHaveBeenCalledTimes(4);
  });
});
