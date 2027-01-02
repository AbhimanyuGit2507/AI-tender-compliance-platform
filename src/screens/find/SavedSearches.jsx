import { Link } from 'react-router-dom';
import { Settings2 } from 'lucide-react';
import { useSavedSearches } from '../../data/phase2';
import { toFind } from '../../lib/alerts';
import { tx } from '../../lib/i18n';

const KEYS = ['q', 'state', 'category', 'closing', 'value', 'fit'];

/** The person's alerts as one-click filters above the list. */
export function SavedSearches({ current, onApply }) {
  const q = useSavedSearches();
  if (q.isError || !q.data?.length) return null;
  return (
    <div className="saved-row" aria-label={tx('Your alerts')}>
      {q.data.map((s) => {
        const filters = toFind(s.filters);
        return (
          <button key={s.id} type="button" className="chip-toggle" aria-pressed={KEYS.every((k) => String(filters[k] ?? '') === String(current?.[k] ?? ''))} onClick={() => onApply(filters)}>
            {s.name}{' '}
            {s.new_count > 0 && <span className="chip-count">{tx('{n} new', { n: s.new_count })}</span>}
          </button>
        );
      })}
      <Link className="link-btn small" to="/alerts"><Settings2 aria-hidden="true" />{tx('Manage alerts')}</Link>
    </div>
  );
}
