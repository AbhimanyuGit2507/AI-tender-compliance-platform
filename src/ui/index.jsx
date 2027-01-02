import { useEffect, useId, useRef, useState, useCallback, createContext, useContext } from 'react';
import { useLocation } from 'react-router-dom';
import { createPortal } from 'react-dom';
import {
  X,
  Clock,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  CircleHelp,
  Check,
  AlertCircle,
  Info,
  RotateCcw,
} from 'lucide-react';
import { closingInfo, formatINR, formatINRShort } from '../lib/format';
import { GLOSSARY } from '../lib/glossary';
import { creditsText } from '../lib/costState';
import { Thinking } from './Working';
import { msg, tx } from '../lib/i18n';

export { Thinking, Working } from './Working';

const cx = (...c) => c.filter(Boolean).join(' ');

/* ── Button ───────────────────────────────────────────── */
export function Button({
  variant = 'secondary',
  size,
  block,
  loading,
  busyLabel, // what the button is doing while `loading`, shown with the time spent
  cost,
  costNote = true,
  icon: Icon,
  children,
  className,
  as: As = 'button',
  type,
  ...rest
}) {
  // After `rest`, so that disabled={false} from the caller cannot switch a working button back on.
  const own = As === 'button' ? { type: type || 'button', disabled: rest.disabled || loading } : {};
  return (
    <As
      className={cx('btn', `btn-${variant}`, size && `btn-${size}`, block && 'btn-block', className)}
      aria-busy={loading || undefined}
      {...rest}
      {...own}
    >
      {loading ? <span className="spinner" aria-hidden="true" /> : Icon ? <Icon aria-hidden="true" /> : null}
      {loading && busyLabel ? <Thinking label={busyLabel} /> : children}
      {!(loading && busyLabel) && typeof cost === 'number' && (
        <span className="btn-cost">· {cost === 0 ? tx('free') : creditsText(cost)}</span>
      )}
      {!(loading && busyLabel) && cost !== null && typeof cost === 'object' && (
        <span className="btn-cost">
          {cost.credits != null && <>· {cost.credits === 0 && !costNote ? tx('free') : creditsText(cost.credits)}</>}
          {costNote && cost.note && <> · {cost.note}</>}
        </span>
      )}
    </As>
  );
}

/**
 * Cost helper text for a compact CTA (Button with costNote={false}) where the full
 * "25 credits, refunded if it fails" would wrap inside the button. `cost` comes from lib/costState.
 */
export function CostNote({ cost, className }) {
  if (!cost?.note) return null;
  return <span className={cx('cost-note', cost.reason !== 'charge' && 'cost-note-free', className)}>{cost.note}</span>;
}

export function IconButton({ label, icon: Icon, className, ...rest }) {
  return (
    <button type="button" className={cx('icon-btn', className)} aria-label={label} title={label} {...rest}>
      <Icon aria-hidden="true" />
    </button>
  );
}

/* ── Fields ───────────────────────────────────────────── */
export function Field({ label, hint, error, children, term, className }) {
  const id = useId();
  const hintId = hint ? `${id}-hint` : undefined;
  const errId = error ? `${id}-err` : undefined;
  const child = typeof children === 'function'
    ? children({ id, 'aria-describedby': [hintId, errId].filter(Boolean).join(' ') || undefined, 'aria-invalid': error ? true : undefined })
    : children;
  return (
    <div className={cx('field', className)}>
      {label && (
        <label className="field-label" htmlFor={id}>
          {term ? <Term k={term}>{label}</Term> : label}
        </label>
      )}
      {child}
      {hint && !error && <span id={hintId} className="field-hint">{hint}</span>}
      {error && <span id={errId} className="field-error" role="alert">{error}</span>}
    </div>
  );
}

/* ── Glossary term ────────────────────────────────────── */
export function Term({ k, children }) {
  const [open, setOpen] = useState(false);
  const entry = GLOSSARY[k];
  const id = useId();
  if (!entry) return children;
  return (
    <span
      className="term"
      tabIndex={0}
      aria-describedby={open ? id : undefined}
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      onFocus={() => setOpen(true)}
      onBlur={() => setOpen(false)}
      onKeyDown={(e) => e.key === 'Escape' && setOpen(false)}
    >
      {children || entry.term}
      {open && (
        <span role="tooltip" id={id} className="term-pop">
          {entry.en}
          <span className="hi" lang="hi">{entry.hi}</span>
        </span>
      )}
    </span>
  );
}

/* ── Badges, stamp, countdown, money ──────────────────── */
export function Badge({ tone, icon: Icon, children, className }) {
  return (
    <span className={cx('badge', tone && `badge-${tone}`, className)}>
      {Icon && <Icon aria-hidden="true" />}
      {children}
    </span>
  );
}

const STAMPS = {
  ELIGIBLE: { tone: 'pass', label: msg('Eligible'), Icon: CheckCircle2 },
  QUALIFIED: { tone: 'pass', label: msg('Likely eligible'), Icon: CheckCircle2 },
  NOT_ELIGIBLE: { tone: 'fail', label: msg('Not eligible'), Icon: XCircle },
  DISQUALIFIED: { tone: 'fail', label: msg('Likely not eligible'), Icon: XCircle },
  CONDITIONALLY_ELIGIBLE: { tone: 'warn', label: msg('Check needed'), Icon: AlertTriangle },
  NEEDS_REVIEW: { tone: 'warn', label: msg('Check clauses'), Icon: AlertTriangle },
  PROFILE_INCOMPLETE: { tone: 'none', label: msg('Add company details'), Icon: CircleHelp },
  NEEDS_PROFILE: { tone: 'none', label: msg('Add company details'), Icon: CircleHelp },
  NOT_CHECKED: { tone: 'none', label: msg('Not checked'), Icon: CircleHelp },
};

export const verdictLabel = (verdict) => tx((STAMPS[verdict] || STAMPS.NOT_CHECKED).label);

export function VerdictStamp({ verdict, size, land }) {
  const s = STAMPS[verdict] || STAMPS.NOT_CHECKED;
  return (
    <span className={cx('stamp', `stamp-${s.tone}`, size === 'sm' && 'stamp-sm', land && 'stamp-land')}>
      <s.Icon aria-hidden="true" />
      {tx(s.label)}
    </span>
  );
}

export function Countdown({ at, showWhen }) {
  const info = closingInfo(at);
  return (
    <span
      className={cx('countdown', info.tone === 'soon' && 'countdown-soon', info.tone === 'closed' && 'countdown-closed')}
      title={info.when || undefined}
    >
      <Clock aria-hidden="true" />
      {info.label}
      {showWhen && info.when && <span className="faint">({info.when})</span>}
    </span>
  );
}

export function Money({ value, fallback = tx('Not found'), short = true }) {
  const text = short ? formatINRShort(value) : formatINR(value);
  return <span className={cx('money', !text && 'faint')}>{text || fallback}</span>;
}

/* ── Meter, steps ─────────────────────────────────────── */
export function Meter({ value, label }) {
  const v = Math.max(0, Math.min(100, Number(value) || 0));
  return (
    <div className="meter" role="progressbar" aria-valuenow={v} aria-valuemin={0} aria-valuemax={100} aria-label={label}>
      <span style={{ width: `${v}%` }} />
    </div>
  );
}

export function Steps({ steps }) {
  return (
    <ol className="steps" aria-live="polite">
      {steps.map((s) => (
        <li key={s.label} className={cx('step', s.state)}>
          <span className="step-dot" aria-hidden="true">
            {s.state === 'done' ? <Check /> : s.state === 'failed' ? <X /> : s.state === 'active' ? <span className="spinner" /> : null}
          </span>
          <span>{s.label}</span>
          <span className="visually-hidden">{tx(s.state === 'done' ? 'done' : s.state === 'active' ? 'in progress' : s.state === 'failed' ? 'failed' : 'waiting')}</span>
        </li>
      ))}
    </ol>
  );
}

/* ── Notices, empty, error, skeleton ──────────────────── */
const NOTICE_ICON = { warn: AlertTriangle, fail: AlertCircle, pass: CheckCircle2, info: Info };

export function Notice({ tone = 'info', children, action, className }) {
  const Icon = NOTICE_ICON[tone];
  return (
    <div className={cx('notice', tone !== 'info' && `notice-${tone}`, className)} role={tone === 'fail' ? 'alert' : undefined}>
      <Icon aria-hidden="true" />
      <div className="grow">{children}</div>
      {action}
    </div>
  );
}

export function EmptyState({ icon: Icon, title, children, actions }) {
  return (
    <div className="empty">
      {Icon && <Icon aria-hidden="true" />}
      <h3>{title}</h3>
      {children && <p>{children}</p>}
      {actions && <div className="row">{actions}</div>}
    </div>
  );
}

export function ErrorState({ title = tx('This didn’t load.'), error, onRetry }) {
  return (
    <div className="empty" role="alert">
      <AlertCircle aria-hidden="true" />
      <h3>{title}</h3>
      <p>{error?.message || tx('Check your connection and try again.')}</p>
      {onRetry && <Button icon={RotateCcw} onClick={onRetry}>{tx('Try again')}</Button>}
    </div>
  );
}

export function Skeleton({ h = 16, w = '100%', className }) {
  return <div className={cx('skeleton', className)} style={{ height: h, width: w }} aria-hidden="true" />;
}

export function SkeletonList({ rows = 3, h = 72 }) {
  return (
    <div className="stack-sm" aria-busy="true" aria-label={tx('Loading')}>
      {Array.from({ length: rows }, (_, i) => <Skeleton key={i} h={h} />)}
    </div>
  );
}

/* ── Overlay plumbing: focus trap + Esc ───────────────── */
function useOverlay(open, onClose) {
  const ref = useRef(null);
  // Keep the latest onClose without re-running the trap: a re-run on every parent render
  // moved focus to the first focusable (the Close button), so a typed space closed the dialog.
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    onCloseRef.current = onClose;
  });
  useEffect(() => {
    if (!open) return undefined;
    const prev = document.activeElement;
    const node = ref.current;
    const focusables = () =>
      node ? [...node.querySelectorAll('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])')].filter((el) => !el.disabled) : [];
    const first = node?.querySelector('[data-autofocus]') || focusables()[0];
    first?.focus();
    const onKey = (e) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        onCloseRef.current?.();
      }
      if (e.key === 'Tab') {
        const els = focusables();
        if (!els.length) return;
        const [a, b] = [els[0], els[els.length - 1]];
        if (e.shiftKey && document.activeElement === a) { e.preventDefault(); b.focus(); }
        else if (!e.shiftKey && document.activeElement === b) { e.preventDefault(); a.focus(); }
      }
    };
    document.addEventListener('keydown', onKey);
    const overflow = document.body.style.overflow;
    document.body.style.overflow = 'hidden';
    return () => {
      document.removeEventListener('keydown', onKey);
      document.body.style.overflow = overflow;
      prev?.focus?.();
    };
  }, [open]);
  return ref;
}

/** `busy`: work is running that closing would stop, so only Cancel and the cross close it, not Escape or a click beside it. */
export function Dialog({ open, onClose, title, description, children, footer, wide, busy }) {
  const leave = busy ? undefined : onClose;
  const ref = useOverlay(open, leave);
  const titleId = useId();
  if (!open) return null;
  return createPortal(
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && leave?.()}>
      <div ref={ref} className={cx('dialog', wide && 'dialog-wide')} role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <div className="dialog-head">
          <div className="stack-sm">
            <h2 id={titleId}>{title}</h2>
            {description && <p className="muted small">{description}</p>}
          </div>
          {onClose && <IconButton label={tx('Close')} icon={X} onClick={onClose} />}
        </div>
        <div className="dialog-body">{children}</div>
        {footer && <div className="dialog-foot">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
}

export function Sheet({ open, onClose, title, children, actions }) {
  const ref = useOverlay(open, onClose);
  const titleId = useId();
  if (!open) return null;
  return createPortal(
    <div className="sheet-overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose?.()}>
      <aside ref={ref} className="sheet" role="dialog" aria-modal="true" aria-labelledby={titleId}>
        <div className="sheet-head">
          <h2 id={titleId} style={{ fontSize: 'var(--t-lg)' }}>{title}</h2>
          <div className="row">
            {actions}
            <IconButton label={tx('Close')} icon={X} onClick={onClose} />
          </div>
        </div>
        <div className="sheet-body">{children}</div>
      </aside>
    </div>,
    document.body,
  );
}

/* ── Menu ─────────────────────────────────────────────── */
export function Menu({ trigger, children, label }) {
  const [open, setOpen] = useState(false);
  const wrap = useRef(null);
  // The item in focus goes away with the menu: the keyboard goes back to the button that opened it.
  const close = () => {
    setOpen(false);
    wrap.current?.querySelector('[aria-haspopup="menu"]')?.focus();
  };
  useEffect(() => {
    if (!open) return undefined;
    const onDoc = (e) => { if (!wrap.current?.contains(e.target)) setOpen(false); };
    const onKey = (e) => { if (e.key === 'Escape') close(); };
    document.addEventListener('mousedown', onDoc);
    document.addEventListener('keydown', onKey);
    wrap.current?.querySelector('.menu .menu-item')?.focus();
    return () => {
      document.removeEventListener('mousedown', onDoc);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);
  const onMenuKey = (e) => {
    if (!['ArrowDown', 'ArrowUp'].includes(e.key)) return;
    e.preventDefault();
    const items = [...wrap.current.querySelectorAll('.menu .menu-item')];
    const i = items.indexOf(document.activeElement);
    const next = e.key === 'ArrowDown' ? (i + 1) % items.length : (i - 1 + items.length) % items.length;
    items[next]?.focus();
  };
  return (
    <div className="menu-wrap" ref={wrap}>
      {trigger({ 'aria-haspopup': 'menu', 'aria-expanded': open, onClick: () => setOpen((o) => !o) })}
      {open && (
        <div className="menu" role="menu" aria-label={label} onKeyDown={onMenuKey} onClick={close}>
          {children}
        </div>
      )}
    </div>
  );
}

export function MenuItem({ icon: Icon, children, danger, as: As = 'button', ...rest }) {
  return (
    <As role={rest['aria-checked'] === undefined ? 'menuitem' : 'menuitemradio'} className={cx('menu-item', danger && 'danger')} {...(As === 'button' ? { type: 'button' } : {})} {...rest}>
      {Icon && <Icon aria-hidden="true" />}
      {children}
    </As>
  );
}

/* ── Toasts ───────────────────────────────────────────── */
const ToastCtx = createContext({ toast: () => {} });

export function ToastProvider({ children }) {
  const [items, setItems] = useState([]);
  const remove = useCallback((id) => setItems((xs) => xs.filter((t) => t.id !== id)), []);
  const toast = useCallback((message, tone = 'success') => {
    const id = `${Date.now()}-${Math.random()}`;
    setItems((xs) => [...xs.slice(-2), { id, message, tone }]);
    setTimeout(() => remove(id), tone === 'error' ? 7000 : 4000);
  }, [remove]);
  return (
    <ToastCtx.Provider value={{ toast }}>
      {children}
      <div className="toasts" aria-live="polite" aria-atomic="false">
        {items.map((t) => (
          <div key={t.id} className={cx('toast', `toast-${t.tone}`)} role={t.tone === 'error' ? 'alert' : 'status'}>
            {t.tone === 'error' ? <AlertCircle aria-hidden="true" /> : t.tone === 'info' ? <Info aria-hidden="true" /> : <CheckCircle2 aria-hidden="true" />}
            <span>{t.message}</span>
            <IconButton label={tx('Close')} icon={X} onClick={() => remove(t.id)} />
          </div>
        ))}
      </div>
    </ToastCtx.Provider>
  );
}

export const useToast = () => useContext(ToastCtx);

/* ── Tabs (URL-driven: pass hrefs via Link) ───────────── */

/** On a phone the tab strip scrolls sideways: keep the open tab in sight. Moves the strip only, never the page. */
export function useOpenTabInView(open) {
  const ref = useRef(null);
  useEffect(() => {
    const strip = ref.current;
    const tab = strip?.querySelector('[aria-selected="true"], [aria-current="page"]');
    if (tab) strip.scrollLeft = tab.offsetLeft - strip.offsetLeft - (strip.clientWidth - tab.offsetWidth) / 2;
  }, [open]);
  return ref;
}

export function TabList({ label, children }) {
  const ref = useOpenTabInView(useLocation().pathname);
  const onKeyDown = (e) => {
    if (!['ArrowRight', 'ArrowLeft'].includes(e.key)) return;
    const tabs = [...e.currentTarget.querySelectorAll('[role="tab"]')];
    const i = tabs.indexOf(document.activeElement);
    const next = e.key === 'ArrowRight' ? (i + 1) % tabs.length : (i - 1 + tabs.length) % tabs.length;
    tabs[next]?.focus();
  };
  return (
    <div ref={ref} className="tabs" role="tablist" aria-label={label} onKeyDown={onKeyDown}>
      {children}
    </div>
  );
}

export { cx };
