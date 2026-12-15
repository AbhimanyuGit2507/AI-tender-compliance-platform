// The tender read on /try, carried into the account after sign-up (SignIn migrates it).
// localStorage so it survives a new tab (e.g. opening the email code link); logout clears bidkaro_* keys.
const KEY = 'bidkaro_guest_tender';
const MAX_AGE_MS = 24 * 3600 * 1000;

export function saveGuestTender({ id, trialId, anonSessionId, title }) {
  try {
    localStorage.setItem(KEY, JSON.stringify({ id: id || null, trialId: trialId || null, anonSessionId: anonSessionId || null, title: title || null, savedAt: Date.now() }));
  } catch {
    /* storage blocked: the hand-off is best effort */
  }
}

export function readGuestTender() {
  try {
    const raw = localStorage.getItem(KEY) || sessionStorage.getItem(KEY);
    if (!raw) return null;
    const t = JSON.parse(raw);
    if (!t || (t.savedAt && Date.now() - t.savedAt > MAX_AGE_MS)) {
      clearGuestTender();
      return null;
    }
    return t;
  } catch {
    return null;
  }
}

export function clearGuestTender() {
  try {
    localStorage.removeItem(KEY);
    sessionStorage.removeItem(KEY);
  } catch {
    /* ignore */
  }
}
