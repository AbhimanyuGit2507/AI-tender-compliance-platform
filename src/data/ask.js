// Ask: the saved conversation about one tender, and the live answer while it streams.
import { useCallback, useEffect, useRef, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import api from '../services/api';
import { postSSE } from '../services/sse';
import { invalidateBilling } from './hooks';
import { tx } from '../lib/i18n';

const keys = { messages: (id) => ['ask', id], suggestions: (id) => ['ask-suggestions', id] };

export function useAskMessages(id) {
  return useQuery({
    queryKey: keys.messages(id),
    queryFn: async () => (await api.request(`/api/rag/${id}/messages`)).items || [],
  });
}

export function useAskSuggestions(id) {
  return useQuery({
    queryKey: keys.suggestions(id),
    queryFn: async () => (await api.request(`/api/rag/${id}/suggestions`)).items || [],
    staleTime: 5 * 60_000,
  });
}

/** Pages where all these words stand. Free, no AI. */
export function useFindInTender(id, words) {
  return useQuery({
    queryKey: ['find', id, words],
    queryFn: () => api.request(`/api/rag/${id}/find?q=${encodeURIComponent(words)}`),
    enabled: words.length >= 2,
    staleTime: 5 * 60_000,
  });
}

export function useClearAsk(id) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.request(`/api/rag/${id}/messages`, { method: 'DELETE' }),
    onSuccess: () => qc.setQueryData(keys.messages(id), []),
  });
}

/**
 * Ask one question. `live` is the turn in progress: { question, text, stage, error }.
 * When the answer ends, both messages move into the saved conversation.
 */
export function useAskStream(id) {
  const qc = useQueryClient();
  const [live, setLive] = useState(null);
  const ctrl = useRef(null);

  useEffect(() => () => ctrl.current?.abort(), []);

  const ask = useCallback(async (question, language) => {
    if (ctrl.current) return;
    const c = new AbortController();
    ctrl.current = c;
    let finished = false;
    setLive({ question, text: '', stage: 'searching', error: null });
    const fail = (message, code) => setLive((s) => s && { ...s, stage: 'failed', error: message, code });
    try {
      await postSSE(`/api/rag/${id}/stream`, { question, language }, {
        signal: c.signal,
        onEvent: ({ type, data }) => {
          if (type === 'status') setLive((s) => s && { ...s, stage: data.stage });
          else if (type === 'delta') setLive((s) => s && { ...s, stage: 'writing', text: s.text + (data.text || '') });
          else if (type === 'error') {
            finished = true;
            fail(`${data.detail || tx('The answer stopped before it finished.')}${data.refunded ? ` ${tx('You were not charged.')}` : ''}`, data.code);
          } else if (type === 'done') {
            finished = true;
            qc.setQueryData(keys.messages(id), (old = []) => [
              ...old,
              { id: `q-${data.message_id}`, role: 'user', text: question },
              { id: data.message_id, role: 'assistant', text: data.answer, language, citations: data.citations || [], followups: data.followups || [], answered: data.answered, confidence: data.confidence, charged: data.credits_deducted },
            ]);
            setLive(null);
          }
        },
      });
      if (!finished) fail(tx('The connection dropped before the answer finished. Reopen this page in a moment: if it was saved, it will be here.'), 'dropped');
    } catch (e) {
      if (c.signal.aborted) {
        // Stopped by the user. The server still finishes and saves the answer, so pick it up later.
        setLive(null);
        setTimeout(() => qc.invalidateQueries({ queryKey: keys.messages(id) }), 4000);
      } else fail(e.message, e.code);
    } finally {
      ctrl.current = null;
      invalidateBilling(qc);
    }
  }, [id, qc]);

  const stop = useCallback(() => ctrl.current?.abort(), []);
  const dismiss = useCallback(() => setLive(null), []);
  return { live, ask, stop, dismiss, busy: Boolean(live) && live.stage !== 'failed' };
}
