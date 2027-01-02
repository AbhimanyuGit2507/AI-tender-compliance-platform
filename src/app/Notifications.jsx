import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Bell } from 'lucide-react';
import { useMarkRead, useNotifications } from '../data/phase2';
import { useToast } from '../ui';
import { formatRelative } from '../lib/format';
import { tx } from '../lib/i18n';

/** Bell with unread count; opens a short list of reminders. Hidden if the endpoint is unavailable. */
export function NotificationsBell() {
  const q = useNotifications();
  const markRead = useMarkRead();
  const [open, setOpen] = useState(false);
  const wrap = useRef(null);
  const { toast } = useToast();
  const read = (ids) => markRead.mutate(ids, { onError: (e) => toast(e.message, 'error') });

  useEffect(() => {
    if (!open) return undefined;
    wrap.current?.querySelector('[role="dialog"]')?.focus();
    const onDoc = (e) => !wrap.current?.contains(e.target) && setOpen(false);
    const onKey = (e) => {
      if (e.key !== 'Escape') return;
      setOpen(false);
      wrap.current?.querySelector('.bell')?.focus();
    };
    document.addEventListener('mousedown', onDoc);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDoc);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  if (q.isError || !q.data) return null;
  const { items = [], unread_count: unread = 0 } = q.data;

  return (
    <div className="menu-wrap" ref={wrap}>
      <button
        type="button"
        className="icon-btn bell"
        aria-label={unread ? tx('Reminders, {unread} unread', { unread }) : tx('Reminders')}
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <Bell aria-hidden="true" />
        {unread > 0 && <span className="bell-dot" aria-hidden="true">{unread > 9 ? '9+' : unread}</span>}
      </button>
      {open && (
        <div className="menu notif-panel" role="dialog" tabIndex={-1} aria-label={tx('Reminders')}>
          <div className="row-between notif-head">
            <span className="strong small">{tx('Reminders')}</span>
            {unread > 0 && <button type="button" className="link-btn small" onClick={() => read(undefined)}>{tx('Mark all read')}</button>}
          </div>
          {items.length === 0 ? (
            <p className="small muted notif-empty">{tx('No reminders. We tell you here before a deadline, a guarantee expiry or a document expiry.')}</p>
          ) : (
            <ul className="notif-list">
              {items.slice(0, 12).map((n) => (
                <li key={n.id} className={n.read ? '' : 'unread'}>
                  <Link to={n.link || '/today'} onClick={() => { setOpen(false); if (!n.read) read([n.id]); }}>
                    <span className="small strong">{n.title}</span>
                    {n.body && <span className="xsmall muted">{n.body}</span>}
                    <span className="xsmall faint">{formatRelative(n.created_at)}</span>
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
