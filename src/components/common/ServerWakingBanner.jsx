import { useEffect, useState } from 'react';

/** Shown while a request is being retried because the API is waking up or restarting. */
export default function ServerWakingBanner() {
  const [waking, setWaking] = useState(false);
  useEffect(() => {
    const on = (e) => setWaking(Boolean(e.detail?.waking));
    window.addEventListener('bidbharo:server-waking', on);
    return () => window.removeEventListener('bidbharo:server-waking', on);
  }, []);
  if (!waking) return null;
  return (
    <div role="status" style={{ position: 'fixed', top: 12, left: '50%', transform: 'translateX(-50%)', zIndex: 1000,
      background: '#1f2a44', color: '#fff', padding: '8px 16px', borderRadius: 8, fontSize: 14,
      boxShadow: '0 4px 16px rgba(0,0,0,.25)' }}>
      Server is waking up. This takes up to a minute. Your work is safe.
    </div>
  );
}
