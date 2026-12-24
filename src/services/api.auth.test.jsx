import { afterEach, expect, test, vi } from 'vitest';
import api from './api';

afterEach(() => vi.unstubAllGlobals());

test.each([
  ['login', () => api.login('a@b.in', 'x')],
  ['sendOtp', () => api.sendOtp('a@b.in')],
  ['loginWithGoogle', () => api.loginWithGoogle('t')],
])('%s says the server could not be reached instead of "Failed to fetch"', async (_name, call) => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('Failed to fetch')));
  await expect(call()).rejects.toThrow(/could not reach bidbharo/i);
});
