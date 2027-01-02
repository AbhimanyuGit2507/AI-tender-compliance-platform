import { afterEach, expect, it, vi } from 'vitest';
import { api } from './api';

afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); vi.restoreAllMocks(); });

it('downloads the pre-bid questions from the address of the API', async () => {
  vi.stubEnv('VITE_API_URL', 'https://api.test/');
  vi.stubGlobal('fetch', vi.fn(async () => new Response('docx', { status: 200, headers: { 'content-type': 'application/octet-stream' } })));
  vi.stubGlobal('URL', Object.assign(URL, { createObjectURL: () => 'blob:x', revokeObjectURL: () => {} }));
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  await api.downloadPreBidDocx('t1');
  expect(fetch.mock.calls[0][0]).toBe('https://api.test/api/compliance/t1/pre-bid-queries/export');
  expect(click).toHaveBeenCalledOnce();
});
