// Server state of the bid file and the price (backend/app/services/bidpack).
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
  return useMutation({
    mutationFn,
    scope: { id: `pack-${id}` },
    onSuccess: (pack) => qc.setQueryData(packKey(id), pack),
    onError: (e) => { if (e.status === 409) qc.invalidateQueries({ queryKey: packKey(id), exact: true }); }, // what the user confirmed has changed: show it again
  });
}
export const useUpdatePack = (id) => usePackChange(id, (patch) => api.updateBidPack(id, patch));
export const useUploadPackFile = (id) => usePackChange(id, ({ file, itemId, cover }) => api.uploadPackFile(id, file, { itemId, cover }));
export const useDeletePackFile = (id) => usePackChange(id, (fileId) => api.deletePackFile(id, fileId));

/** The price is part of the pack, so a saved rate makes the pack refetch. */
function usePriceChange(id, mutationFn) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn,
    scope: { id: `price-${id}` }, // one save at a time, so an older one never lands last
    onSuccess: (boq) => {
      qc.setQueryData(qk.boq(id), boq);
      qc.invalidateQueries({ queryKey: packKey(id) });
    },
  });
}
export const useSaveRates = (id) => usePriceChange(id, (rates) => api.updateBOQRates(id, rates));
export const useSavePricing = (id) => usePriceChange(id, (pricing) => api.updatePricing(id, pricing));
