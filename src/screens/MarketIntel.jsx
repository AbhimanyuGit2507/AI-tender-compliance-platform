import { useState } from 'react';
import { Award, Building2, Link2Off, Search, Tags } from 'lucide-react';
import { Button, EmptyState, ErrorState, Notice, SkeletonList } from '../ui';
import { useAwards } from '../data/platform';
import { formatINRShort, pluralize } from '../lib/format';
import { useTitle } from '../lib/useTitle';
import './screens.css';

const GROUPS = [
  { id: 'winner', label: 'Winners', column: 'Company', icon: Award },
  { id: 'dept', label: 'Departments', column: 'Department', icon: Building2 },
  { id: 'cat', label: 'Categories', column: 'Category', icon: Tags },
];
// Why there is nothing to show. Never filled with sample numbers.
const UNAVAILABLE = {
  not_connected: { icon: Link2Off, title: 'Award data isn’t connected yet', text: 'When it is switched on, you will see who wins tenders in your state, and at what total value.' },
  daily_limit: { icon: Award, title: 'Today’s award lookups are used up', text: 'They start again tomorrow. Anything opened in the last 24 hours still works.' },
  not_found: { icon: Award, title: 'No award records found', text: 'Clear the state or choose another grouping.' },
};
const count = (n) => (typeof n === 'number' ? n.toLocaleString('en-IN') : '—');

export default function MarketIntel() {
  useTitle('Award data');
  const [groupBy, setGroupBy] = useState('winner');
  const [draft, setDraft] = useState('');
  const [state, setState] = useState(''); // sent only on submit: each lookup counts against a daily limit
  const q = useAwards(groupBy, state);
  const group = GROUPS.find((g) => g.id === groupBy);

  return (
    <div className="page">
      <div className="page-head">
        <div><p>Contracts already awarded: who won, how many and for how much. From India Tenders Register, refreshed daily.</p></div>
      </div>
      <div className="stack">
        <div className="filters">
          {GROUPS.map(({ id, label, icon: Icon }) => (
            <button key={id} type="button" className="chip-toggle" aria-pressed={groupBy === id} onClick={() => setGroupBy(id)}>
              <Icon size={14} aria-hidden="true" /> {label}
            </button>
          ))}
          <form className="row" onSubmit={(e) => { e.preventDefault(); setState(draft.trim()); }}>
            <input className="input" style={{ width: 200 }} aria-label="State" placeholder="State, e.g. Maharashtra" maxLength={60}
              value={draft} onChange={(e) => setDraft(e.target.value)} />
            <Button type="submit" icon={Search}>Show</Button>
          </form>
          {state && <button type="button" className="link-btn" onClick={() => { setDraft(''); setState(''); }}>All states</button>}
        </div>
        {q.isLoading ? <SkeletonList rows={6} h={46} />
          : q.isError ? <ErrorState error={q.error} onRetry={q.refetch} />
            : <Awards payload={q.data} column={group.column} onRetry={q.refetch} />}
      </div>
    </div>
  );
}

function Awards({ payload, column, onRetry }) {
  if (!payload?.available) {
    const why = UNAVAILABLE[payload?.code];
    if (!why) return <ErrorState title="Award data didn’t load." error={{ message: payload?.reason || 'The register did not answer.' }} onRetry={onRetry} />;
    return <EmptyState icon={why.icon} title={why.title}>{why.text}</EmptyState>;
  }
  const { items = [], total, note } = payload.data || {};
  if (!items.length) return <EmptyState icon={Award} title="No award records found">Clear the state or choose another grouping.</EmptyState>;
  return (
    <>
      {note && <Notice>{note}</Notice>}
      {typeof total?.contracts === 'number' && (
        <p className="small muted">
          {pluralize(total.contracts, 'contract')}{total.value_inr ? ` worth ${formatINRShort(total.value_inr)}` : ''} on record
        </p>
      )}
      <div className="panel table-wrap">
        <table className="table">
          <thead>
            <tr>
              <th scope="col">{column}</th>
              <th scope="col" className="num">Contracts</th>
              <th scope="col" className="num">Total value</th>
              <th scope="col" className="num">Share</th>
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
