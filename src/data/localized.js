// What a tab shows, in the reader's language: { English sentence: translated }. The server keeps each translation; it is free.
import { createContext, useContext } from 'react';
import { useQuery } from '@tanstack/react-query';
import api from '../services/api';

const same = (text) => text;
export const TrCtx = createContext(same);
/** tr(sentence): the sentence in the chosen language, or as it is when there is no translation of it. */
export const useTr = () => useContext(TrCtx);

/** `sig` changes when the tab's own sentences change (a re-check, a corrigendum), so that new ones are translated too. */
export function useLocalized(id, part, language, sig) {
  return useQuery({
    queryKey: ['localized', id, part, language, sig],
    queryFn: () => api.localizedResults(id, part, language),
    enabled: language !== 'en',
    staleTime: Infinity,
    retry: false,
    placeholderData: (old, q) => (q?.queryKey[3] === language ? old : undefined),
  });
}
