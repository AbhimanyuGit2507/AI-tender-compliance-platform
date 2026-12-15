import { useEffect, useState } from 'react';
import { formatINR, formatINRShort, parseINR } from '../../lib/format';

export const GSTIN_RE = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;
export const PAN_RE = /^[A-Z]{5}[0-9]{4}[A-Z]$/;
export const UDYAM_RE = /^UDYAM-[A-Z]{2}-[0-9]{2}-[0-9]{7}$/;

export const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

/**
 * Form state that follows the server until the user edits it.
 * A refetch (e.g. after a document upload fills in facts) never wipes unsaved edits.
 */
export function useServerForm(server) {
  const [form, setForm] = useState(server);
  const [base, setBase] = useState(server);
  const dirty = !same(form, base);
  if (base !== server) {
    setBase(server);
    if (!dirty) setForm(server);
  }
  return { form, setForm, dirty, reset: () => setForm(server) };
}

/** Warn before closing or reloading the tab with unsaved changes. */
export function useUnsavedWarning(dirty) {
  useEffect(() => {
    if (!dirty) return undefined;
    const onBeforeUnload = (e) => {
      e.preventDefault();
      e.returnValue = '';
    };
    window.addEventListener('beforeunload', onBeforeUnload);
    return () => window.removeEventListener('beforeunload', onBeforeUnload);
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
  if (!t) return required ? 'Enter an amount.' : null;
  const n = parseINR(t);
  if (n === null) return 'Enter an amount like 4,85,000 or 4.85 cr.';
  if (positive && n <= 0) return 'Enter an amount above zero.';
  return null;
}

/** Live lakh/crore preview of a typed amount. */
export function amountPreview(text) {
  const n = parseINR(text);
  if (n === null || !String(text || '').trim()) return null;
  return n >= 1e5 ? `${formatINR(n)} · ${formatINRShort(n)}` : formatINR(n);
}
