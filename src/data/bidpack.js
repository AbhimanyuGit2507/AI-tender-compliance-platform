// Server state and small rules for the bid file and the price (backend/app/services/bidpack).
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../services/api';
import { qk } from './hooks';

// Under the "generated" key, so making the bid file again refreshes the pack too.
export const packKey = (id) => [...qk.generated(id), 'pack'];

export function useBidPack(id, enabled = true) {
  return useQuery({ queryKey: packKey(id), queryFn: () => api.getBidPack(id), enabled: Boolean(id) && enabled });
}

/** Every change answers with the whole pack: one answer can finish blanks in many papers and close checks. */
function usePackChange(id, mutationFn) {
  const qc = useQueryClient();
  return useMutation({ mutationFn, onSuccess: (pack) => qc.setQueryData(packKey(id), pack) });
}
export const useUpdatePack = (id) => usePackChange(id, (patch) => api.updateBidPack(id, patch));
export const useUploadPackFile = (id) => usePackChange(id, ({ file, itemId, cover }) => api.uploadPackFile(id, file, { itemId, cover }));
export const useDeletePackFile = (id) => usePackChange(id, (fileId) => api.deletePackFile(id, fileId));

/** The price is part of the pack, so a saved rate makes the pack refetch. */
function usePriceChange(id, mutationFn) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn,
    onSuccess: (boq) => {
      qc.setQueryData(qk.boq(id), boq);
      qc.invalidateQueries({ queryKey: packKey(id) });
    },
  });
}
export const useSaveRates = (id) => usePriceChange(id, (rates) => api.updateBOQRates(id, rates));
export const useSavePricing = (id) => usePriceChange(id, (pricing) => api.updatePricing(id, pricing));

const WHO = { 'your CA': 'Needs your CA', 'a notary': 'Needs a notary', 'your bank': 'Needs your bank', 'your client': 'Needs your client' };

/** Badge for one paper: {tone, label}. "Sign and stamp" is said, because we never sign anything. */
export function itemStatus(it) {
  if (it.state === 'after_award') return { tone: null, label: 'Only if you win' };
  if (it.state === 'left_out') return { tone: null, label: 'Not needed' };
  if (it.state === 'needs_other') return { tone: 'navy', label: WHO[it.who] || 'Needs someone else' };
  if (it.state === 'needs_you') return { tone: 'warn', label: it.blank_count ? `${it.blank_count} to fill` : 'Needs you' };
  if (it.files?.length || it.signed_off) return { tone: 'pass', label: 'Done' };
  return { tone: 'pass', label: it.has_document ? 'Ready to sign' : 'Ready' };
}

const NEEDS = { stamp_paper: 'stamp paper', notary: 'a notary', ca: 'your CA' };
export const needsText = (needs = []) => {
  const names = needs.map((n) => NEEDS[n]).filter(Boolean);
  return names.length ? `This paper needs ${names.join(' and ')}.` : '';
};

/** Typed or pasted rates: "1,250.50", "₹ 80", "Rs. 80/-". Returns a plain number string, '' to clear, or null when it is not a rate. */
export function cleanRate(text) {
  const s = String(text ?? '').replace(/₹|rs\.?|inr|\/-|[\s,]/gi, '');
  if (s === '') return '';
  return /^\d{1,11}(\.\d*)?$|^\.\d+$/.test(s) ? s : null;
}

/** A column copied from Excel, for the rows from `start` down. Rows past the end and cells that are not rates are skipped. */
export function pasteRates(text, ids, start) {
  const cells = String(text).replace(/\r/g, '').replace(/\n$/, '').split('\n').map((line) => line.split('\t')[0]);
  const out = {};
  cells.forEach((cell, n) => {
    const rate = cleanRate(cell);
    if (ids[start + n] && rate) out[ids[start + n]] = rate;
  });
  return out;
}

/** The department's rate changed by a percentage, rounded to the paisa without floating point drift. */
export function rateAtPercent(rate, percent) {
  const [r, p] = [Math.round(Number(rate) * 100), Math.round(Number(percent) * 100)];
  if (!Number.isFinite(r) || !Number.isFinite(p) || r <= 0 || p <= -10000) return null;
  return (Math.round((r * (10000 + p)) / 10000) / 100).toFixed(2);
}

// What a named paper is, by the words tenders use. A paper of a known kind is matched only to files of that kind:
// "EPF registration" must never be ticked by a GST registration certificate.
const PAPER_KINDS = [
  [/\bpan\b|permanent account/i, ['pan_card']],
  [/\bgst(in)?\b/i, ['gst_cert']],
  [/udyam|msme|\bmses?\b|\bnsic\b/i, ['msme_udyam']],
  [/turnover/i, ['ca_turnover_cert']],
  [/balance sheet|income tax return|\bitrs?\b|audited/i, ['audited_balance_sheet']],
  [/incorporation|partnership deed|memorandum of association|firm registration/i, ['incorporation_cert']],
  [/solvency/i, ['solvency_cert']],
  [/net ?-?worth/i, ['net_worth_cert']],
  [/completion|performance certificate|experience certificate/i, ['completion_cert']],
  [/work orders?\b|letter of award/i, ['work_order']],
  [/\bepf\b|\besic?\b|provident fund/i, ['epf_esic']],
  [/\biso\b/i, ['iso_cert']],
  [/contractor.*(licen[cs]e|registration|class)|(licen[cs]e|registration|enlistment).*contractor|electrical licen/i, ['contractor_license']],
];

/** {known, doc}: whether we know this kind of paper, and the newest company file of that kind. */
export function findPaper(name, docs) {
  const kind = PAPER_KINDS.find(([re]) => re.test(name || ''));
  if (!kind) return { known: false, doc: null };
  const doc = docs.filter((d) => kind[1].includes(d.doc_type)).sort((a, b) => String(b.created_at || '').localeCompare(String(a.created_at || '')))[0] || null;
  return { known: true, doc };
}
