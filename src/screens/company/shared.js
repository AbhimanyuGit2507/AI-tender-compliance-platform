import { useEffect, useState } from 'react';
import { tx } from '../../lib/i18n';
import { formatINR, formatINRShort, parseINR } from '../../lib/format';

export const GSTIN_RE = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;

/** The last character of a GSTIN is a checksum of the first fourteen, so a mistyped one shows. */
export function gstinAddsUp(gstin) {
  const chars = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ';
  const total = [...gstin.slice(0, 14)].reduce((sum, c, n) => {
    const v = chars.indexOf(c) * (n % 2 ? 2 : 1);
    return sum + Math.floor(v / 36) + (v % 36);
  }, 0);
  return chars[(36 - (total % 36)) % 36] === gstin[14];
}
export const PAN_RE = /^[A-Z]{5}[0-9]{4}[A-Z]$/;
export const UDYAM_RE = /^UDYAM-[A-Z]{2}-[0-9]{2}-[0-9]{7}$/;

export const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/** New server values for what the user has not touched; what they typed stays. */
export function followServer(form, base, server) {
  return Object.fromEntries(Object.keys(server).map((k) => [k, same(form[k], base[k]) ? server[k] : form[k]]));
}

/**
 * Form state that follows the server, field by field, until the user edits that field.
 * A refetch (e.g. after confirming a detail read from a paper) never wipes unsaved edits, and saving never sends back
 * an old value of a field the user did not touch.
 */
export function useServerForm(server, merge = followServer) {
  const [form, setForm] = useState(server);
  const [base, setBase] = useState(server);
  const dirty = !same(form, base);
  if (base !== server) {
    setBase(server);
    setForm(dirty ? merge(form, base, server) : server);
  }
  return { form, setForm, dirty, reset: () => setForm(server) };
}

/** Warn before closing or reloading the page, or following a link in the app, with unsaved changes. */
export function useUnsavedWarning(dirty) {
  useEffect(() => {
    if (!dirty) return undefined;
    const onBeforeUnload = (e) => {
      e.preventDefault();
      e.returnValue = '';
    };
    // The app's router has no way to hold a page change, so the click is asked about before the router sees it.
    const onClick = (e) => {
      const a = e.target.closest?.('a[href]');
      if (!a || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey || a.hasAttribute('download')) return;
      if ((a.target && a.target !== '_self') || a.origin !== window.location.origin || a.pathname === window.location.pathname) return;
      if (window.confirm(tx('You have changes that are not saved. Leave without saving?'))) return;
      e.preventDefault();
      e.stopPropagation();
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    document.addEventListener('click', onClick, true);
    return () => {
      window.removeEventListener('beforeunload', onBeforeUnload);
      document.removeEventListener('click', onClick, true);
    };
  }, [dirty]);
}

/** Last day of March decides the financial year. Returns the ending year of the current FY. */
export function currentFyEnd(now = new Date()) {
  return now.getMonth() >= 3 ? now.getFullYear() + 1 : now.getFullYear();
}

/** 2025 → "2024-25" (the API stores a financial year by its ending year). */
export function fyLabel(endYear) {
  return `${endYear - 1}-${String(endYear).slice(-2)}`;
}

/** Amount as typed in an input: 48500000 → "4,85,00,000". */
export function amountText(value) {
  if (value === null || value === undefined || Number(value) === 0) return '';
  return formatINR(value).slice(1);
}

export function amountError(text, { required = false, positive = false } = {}) {
  const t = String(text || '').trim();
  if (!t) return required ? tx('Enter an amount.') : null;
  const n = parseINR(t);
  if (n === null) return tx('Enter an amount like 4,85,000 or 4.85 cr.');
  if (positive && n <= 0) return tx('Enter an amount above zero.');
  return null;
}

/** Live lakh/crore preview of a typed amount. */
export function amountPreview(text) {
  const n = parseINR(text);
  if (n === null || !String(text || '').trim()) return null;
  return n >= 1e5 ? `${formatINR(n)} · ${formatINRShort(n)}` : formatINR(n);
}
