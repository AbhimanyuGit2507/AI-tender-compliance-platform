import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { MessageSquareText, Search, X } from 'lucide-react';
import { Button, IconButton } from '../../ui';
import { useCredits } from '../../data/hooks';
import { useAskSuggestions, useFindInTender } from '../../data/ask';
import { useCan } from '../../data/platform';
import { costState } from '../../lib/costState';
import { tx, txCount } from '../../lib/i18n';
import { PageChip } from './OverviewTab';

/** The searched words, marked in a line of the tender. */
function Marked({ text, words }) {
  const parts = words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).filter((w) => w.length > 1);
  if (!parts.length) return text;
  return text.split(new RegExp(`(${parts.join('|')})`, 'gi')).map((p, i) => (i % 2 ? <mark key={i}>{p}</mark> : p));
}

/** On the Overview: ask a question about this tender, or find words in its pages for free. */
export function FindBox({ t }) {
  const [text, setText] = useState('');
  const [find, setFind] = useState('');
  const navigate = useNavigate();
  const credits = useCredits();
  const can = useCan(); // a question costs a credit; looking for words is free for everyone
  const suggestions = useAskSuggestions(t.id);
  const found = useFindInTender(t.id, find);
  const q = text.trim();
  const ask = (question) => navigate(`/tenders/${t.id}/ask`, { state: { ask: question } });
  const items = found.data?.items || [];

  return (
    <section className="panel panel-pad findbox" aria-labelledby="findbox-h">
      <h2 id="findbox-h">{tx('Ask or search this tender')}</h2>
      <form onSubmit={(e) => { e.preventDefault(); if (can.edit && q.length >= 3) ask(q); else if (!can.edit && q.length >= 2) setFind(q.slice(0, 120)); }}>
        <input
          className="input"
          value={text}
          maxLength={500}
          aria-label={tx('Your question, or words to find')}
          placeholder={tx('Your question, or words to find')}
          onChange={(e) => setText(e.target.value)}
        />
        {can.edit && <Button type="submit" variant="primary" icon={MessageSquareText} disabled={q.length < 3} cost={costState('question', { costs: credits.data?.costs })} costNote={false} title={tx('An answer with the pages it comes from. Free if the tender doesn’t say.')}>{tx('Ask')}</Button>}
        <Button icon={Search} cost={0} disabled={q.length < 2} loading={found.isFetching} onClick={() => setFind(q.slice(0, 120))}>{tx('Find in pages')}</Button>
      </form>

      {can.edit && !find && suggestions.data?.length > 0 && (
        <div className="findbox-chips" aria-label={tx('Questions to start with')}>
          {suggestions.data.slice(0, 4).map((s) => <button key={s} type="button" className="followup" onClick={() => setText(s)}>{s}</button>)}
        </div>
      )}

      {find && !found.isFetching && (
        <div className="findbox-results" aria-live="polite">
          <div className="row-between">
            <p className="small muted">
              {found.isError ? found.error.message : items.length
                ? tx('{count} with “{words}”', { count: `${txCount(items.length, 'place')}${found.data.more ? '+' : ''}`, words: find })
                : tx('“{words}” is not in the text of this tender. Try fewer or other words.', { words: find })}
            </p>
            <IconButton label={tx('Close results')} icon={X} onClick={() => setFind('')} />
          </div>
          {items.length > 0 && (
            <ul>
              {items.map((i, n) => (
                <li key={n}><PageChip page={i.page_number} docId={i.doc_id} text={i.snippet.replace(/^… | …$/g, '')} /><span className="small"><Marked text={i.snippet} words={[find, ...find.split(/\s+/)]} /></span></li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
