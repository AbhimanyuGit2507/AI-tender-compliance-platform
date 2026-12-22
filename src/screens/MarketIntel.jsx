import { useState } from 'react';
import { Award, Building2, Tags, AlertCircle, RefreshCw } from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { Button, EmptyState, SkeletonList } from '../ui';
import { formatINRShort } from '../lib/format';
import { useTitle } from '../lib/useTitle';
import api from '../services/api';

const GROUPS = [
  { id: 'winner', label: 'Top Winners', icon: Award },
  { id: 'dept', label: 'By Department', icon: Building2 },
  { id: 'cat', label: 'By Category', icon: Tags },
];

export default function MarketIntel() {
  useTitle('Award Intelligence');
  const [groupBy, setGroupBy] = useState('winner');
  const [stateFilter, setStateFilter] = useState('');

  const q = useQuery({
    queryKey: ['market-intel', groupBy, stateFilter],
    queryFn: () => api.getMarketIntelAwards(groupBy, stateFilter.trim()),
    staleTime: 5 * 60 * 1000,
  });

  const payload = q.data;
  const rows = Array.isArray(payload?.data?.results)
    ? payload.data.results
    : Array.isArray(payload?.data?.items)
      ? payload.data.items
      : Array.isArray(payload?.data)
        ? payload.data
        : [];

  return (
    <div className="page">
      <div className="page-head" style={{ flexWrap: 'wrap', gap: 12 }}>
        <div className="stack-sm grow">
          <h1>L1 / AOC Market Intelligence</h1>
          <p className="muted">Historical tender award statistics cached for 24 hours from India Tenders Register.</p>
        </div>
        <div className="row" style={{ gap: 8, flexWrap: 'wrap' }}>
          <input
            className="input"
            placeholder="Filter by state (e.g. Maharashtra)"
            value={stateFilter}
            onChange={(e) => setStateFilter(e.target.value)}
            style={{ width: 220 }}
          />
          <Button size="sm" icon={RefreshCw} onClick={() => q.refetch()}>Refresh</Button>
        </div>
      </div>

      <div className="row" role="tablist" aria-label="Award grouping" style={{ gap: 8, marginBottom: 16 }}>
        {GROUPS.map(({ id, label, icon: Icon }) => (
          <button
            key={id}
            type="button"
            role="tab"
            aria-selected={groupBy === id}
            className={`chip-toggle${groupBy === id ? ' is-on' : ''}`}
            onClick={() => setGroupBy(id)}
          >
            <Icon size={14} aria-hidden="true" /> {label}
          </button>
        ))}
      </div>

      {q.isLoading && <SkeletonList rows={6} h={46} />}
      {!q.isLoading && payload && !payload.available && (
        <EmptyState icon={AlertCircle} title="Award data unavailable">
          {payload.reason || 'Historical L1 / AOC award stats are not available right now. Check back once upstream awards data is configured.'}
        </EmptyState>
      )}
      {!q.isLoading && payload?.available && rows.length === 0 && (
        <EmptyState icon={Award} title="No awards matched this filter">
          Try clearing the state filter or switching to another grouping.
        </EmptyState>
      )}
      {!q.isLoading && payload?.available && rows.length > 0 && (
        <div className="panel table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Name</th>
                <th scope="col" className="num">Awards Won</th>
                <th scope="col" className="num">Total Value</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={r.slug || r.name || i}>
                  <td>{r.name || r.winner || r.department || r.category || '—'}</td>
                  <td className="num">{r.count ?? r.awards_count ?? '—'}</td>
                  <td className="num">{r.total_value_inr ? formatINRShort(r.total_value_inr) : '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

