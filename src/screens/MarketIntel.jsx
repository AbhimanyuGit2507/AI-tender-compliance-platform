import { useState } from 'react';
import { Award, Building2, Link2Off, Search, Tags } from 'lucide-react';
import { Button, EmptyState, ErrorState, Notice, SkeletonList } from '../ui';
import { useAwards } from '../data/platform';
import { formatINRShort } from '../lib/format';
import { msg, tx } from '../lib/i18n';
import { useTitle } from '../lib/useTitle';
import './screens.css';

const GROUPS = [
  { id: 'winner', label: msg('Winners'), column: msg('Company'), icon: Award },
  { id: 'dept', label: msg('Departments'), column: msg('Department'), icon: Building2 },
  { id: 'cat', label: msg('Categories'), column: msg('Category'), icon: Tags },
];
// Why there is nothing to show. Never filled with sample numbers.
const UNAVAILABLE = {
  not_connected: { icon: Link2Off, title: msg('Award data isn’t connected yet'), text: msg('When it is switched on, you will see who wins tenders in your state, and at what total value.') },
  daily_limit: { icon: Award, title: msg('Today’s award lookups are used up'), text: msg('They start again tomorrow. Anything opened in the last 24 hours still works.') },
  not_found: { icon: Award, title: msg('No award records found'), text: msg('Clear the state or choose another grouping.') },
};
const count = (n) => (typeof n === 'number' ? n.toLocaleString('en-IN') : '—');

export default function MarketIntel() {
  useTitle(tx('Award data'));
  const [groupBy, setGroupBy] = useState('winner');
  const [draft, setDraft] = useState('');
  const [state, setState] = useState(''); // sent only on submit: each lookup counts against a daily limit
  const q = useAwards(groupBy, state);
  const group = GROUPS.find((g) => g.id === groupBy);

  return (
    <div className="page">
      <div className="page-head">
        <div><p>{tx('Contracts already awarded: who won, how many and for how much. From India Tenders Register, refreshed daily.')}</p></div>
      </div>
      <div className="stack">
        <div className="filters">
          {GROUPS.map(({ id, label, icon: Icon }) => (
            <button key={id} type="button" className="chip-toggle" aria-pressed={groupBy === id} onClick={() => setGroupBy(id)}>
              <Icon size={14} aria-hidden="true" /> {tx(label)}
            </button>
          ))}
          <form className="row" onSubmit={(e) => { e.preventDefault(); setState(draft.trim()); }}>
            <input className="input" style={{ width: 200 }} aria-label={tx('State')} placeholder={tx('State, e.g. Maharashtra')} maxLength={60}
              value={draft} onChange={(e) => setDraft(e.target.value)} />
            <Button type="submit" icon={Search}>{tx('Show')}</Button>
          </form>
          {state && <button type="button" className="link-btn" onClick={() => { setDraft(''); setState(''); }}>{tx('All states')}</button>}
        </div>
        {q.isLoading ? <SkeletonList rows={6} h={46} />
          : q.isError ? <ErrorState error={q.error} onRetry={q.refetch} />
            : <Awards payload={q.data} column={tx(group.column)} onRetry={q.refetch} />}
      </div>
    </div>
  );
}

function Awards({ payload, column, onRetry }) {
  if (!payload?.available) {
    const why = UNAVAILABLE[payload?.code];
    if (!why) return <ErrorState title={tx('Award data didn’t load.')} error={{ message: payload?.reason || tx('The register did not answer.') }} onRetry={onRetry} />;
    return <EmptyState icon={why.icon} title={tx(why.title)}>{tx(why.text)}</EmptyState>;
  }
  const { items = [], total, note } = payload.data || {};
  if (!items.length) return <EmptyState icon={Award} title={tx('No award records found')}>{tx('Clear the state or choose another grouping.')}</EmptyState>;
  return (
    <>
      {note && <Notice>{note}</Notice>}
      {typeof total?.contracts === 'number' && (
        <p className="small muted">
          {total.value_inr
            ? tx(total.contracts === 1 ? '{n} contract worth {value} on record' : '{n} contracts worth {value} on record', { n: total.contracts, value: formatINRShort(total.value_inr) })
            : tx(total.contracts === 1 ? '{n} contract on record' : '{n} contracts on record', { n: total.contracts })}
        </p>
      )}
      <div className="panel table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th scope="col">{column}</th>
              <th scope="col" className="num">{tx('Contracts')}</th>
              <th scope="col" className="num">{tx('Total value')}</th>
              <th scope="col" className="num">{tx('Share')}</th>
            </tr>
          </thead>
          <tbody>
            {items.map((r) => (
              <tr key={r.name}>
                <td>{r.url ? <a href={r.url} target="_blank" rel="noreferrer">{r.name}</a> : r.name}</td>
                <td className="num">{count(r.contracts)}</td>
                <td className="num">{typeof r.total_value_inr === 'number' ? formatINRShort(r.total_value_inr) : '—'}</td>
                <td className="num">{typeof r.share_pct === 'number' ? `${r.share_pct}%` : '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
