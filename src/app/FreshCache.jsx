import { useLayoutEffect, useRef } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { useAuth } from '../context/AuthContext';

/** Nothing one person or company has loaded is kept for the next: after signing out, an expired session or a change of account. */
export function FreshCache() {
  const { user } = useAuth();
  const qc = useQueryClient();
  const who = user ? `${user.user_id}:${user.tenant_id}` : null;
  const before = useRef(who);
  useLayoutEffect(() => {
    const last = before.current;
    before.current = who;
    if (!last || last === who) return;
    if (who) qc.resetQueries(); // the page on screen stays, so it loads its data again
    else qc.clear();
  }, [who, qc]);
  return null;
}
