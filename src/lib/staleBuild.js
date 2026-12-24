const KEY = 'bidbharo_reloaded_at';
const PAUSE_MS = 60_000;

/**
 * A tab left open across a release asks for page files that no longer exist. Reload once to pick up the new release.
 * If that didn't help within a minute, the error is shown instead of reloading forever.
 */
export function reloadOnStaleBuild(target = window, reload = () => window.location.reload()) {
  target.addEventListener('vite:preloadError', (event) => {
    try {
      const last = Number(sessionStorage.getItem(KEY)) || 0;
      if (Date.now() - last < PAUSE_MS) return;
      sessionStorage.setItem(KEY, String(Date.now()));
    } catch {
      return; // without storage a loop could not be stopped
    }
    event.preventDefault();
    reload();
  });
}
