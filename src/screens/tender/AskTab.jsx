import { useEffect, useRef, useState } from 'react';
import { Send } from 'lucide-react';
import { Button, CostNote, Notice, useToast } from '../../ui';
import { useAsk, useCredits } from '../../data/hooks';
import { PageChip } from './OverviewTab';
import { costState } from '../../lib/costState';

const SUGGESTED = [
  'What is the similar work requirement?',
  'Is there an MSE exemption on EMD?',
  'What is the bid capacity formula?',
  'Which documents go in the technical cover?',
  'What are the penalty and delay clauses?',
];

const storeKey = (id) => `bidbharo_ask_${id}`;

export function AskTab({ t }) {
  const ask = useAsk(t.id);
  const credits = useCredits();
  const { toast } = useToast();
  const [q, setQ] = useState('');
  const [lang, setLang] = useState('en');
  const [msgs, setMsgs] = useState(() => {
    try {
      return JSON.parse(sessionStorage.getItem(storeKey(t.id))) || [];
    } catch {
      return [];
    }
  });
  const endRef = useRef(null);
  const cost = costState('question', { costs: { question: 1, ...credits.data?.costs } });

  useEffect(() => {
    try {
      sessionStorage.setItem(storeKey(t.id), JSON.stringify(msgs.slice(-30)));
    } catch { /* storage full */ }
    endRef.current?.scrollIntoView({ block: 'end', behavior: 'smooth' });
  }, [msgs, t.id]);

  const send = (text) => {
    const question = (text ?? q).trim();
    if (question.length < 2 || ask.isPending) return;
    setQ('');
    setMsgs((m) => [...m, { role: 'q', text: question }]);
    ask.mutate({ question, language: lang }, {
      onSuccess: (res) => {
        const seen = new Set();
        const cites = (res.structured_citations?.length ? res.structured_citations : res.citations || [])
          .filter((c) => c.page_number && !seen.has(c.page_number) && seen.add(c.page_number))
          .slice(0, 6)
          .map((c) => ({ page: c.page_number, text: (c.snippet || c.exact_snippet || '').slice(0, 120) }));
        setMsgs((m) => [...m, { role: 'a', text: res.answer, cites }]);
      },
      onError: (e) => {
        setMsgs((m) => m.slice(0, -1));
        setQ(question);
        if (e.status !== 402) toast(e.message, 'error');
      },
    });
  };

  return (
    <div className="stack">
      {msgs.length === 0 && (
        <div className="stack-sm">
          <p className="muted">Ask anything about this tender. Answers quote the page they come from.</p>
          <div className="suggest">
            {SUGGESTED.map((s) => (
              <button key={s} type="button" className="chip-toggle" onClick={() => send(s)}>{s}</button>
            ))}
          </div>
        </div>
      )}

      <div className="chat" aria-live="polite">
        {msgs.map((m, i) => (
          <div key={i} className={`msg ${m.role === 'q' ? 'msg-q' : 'msg-a'}`}>
            {m.text}
            {m.cites?.length > 0 && (
              <div className="msg-cites">{m.cites.map((c) => <PageChip key={c.page} page={c.page} text={c.text} />)}</div>
            )}
          </div>
        ))}
        {ask.isPending && <div className="msg msg-a muted"><span className="spinner" aria-hidden="true" /> Reading the tender…</div>}
        <div ref={endRef} />
      </div>

      {msgs.length > 0 && <Notice tone="info">Answers come from the tender text. Check the cited page before you rely on one.</Notice>}

      <div className="row" role="group" aria-label="Answer language" style={{ gap: 6 }}>
        <span className="xsmall muted">Answer language:</span>
        {[['en', 'English'], ['hi', 'हिन्दी'], ['hinglish', 'Hinglish']].map(([code, label]) => (
          <button key={code} type="button" className={`chip-toggle${lang === code ? ' is-on' : ''}`} onClick={() => setLang(code)}>{label}</button>
        ))}
      </div>

      <form className="ask-bar" onSubmit={(e) => { e.preventDefault(); send(); }}>
        <label htmlFor="ask-input" className="visually-hidden">Your question</label>
        <input id="ask-input" className="input" value={q} onChange={(e) => setQ(e.target.value)} placeholder="Ask about this tender" maxLength={2000} autoComplete="off" />
        <span className="cta-stack">
          <Button type="submit" variant="primary" icon={Send} loading={ask.isPending} cost={cost} costNote={false} disabled={q.trim().length < 2}>Ask</Button>
          <CostNote cost={cost} />
        </span>
      </form>
    </div>
  );
}
