import { useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Columns3, List, Plus, Search, FolderKanban } from 'lucide-react';
import { Button, Countdown, EmptyState, ErrorState, Money, SkeletonList } from '../ui';
import { BID_STAGES, useTenders } from '../data/hooks';
import { useCan } from '../data/platform';
import { closingInfo, formatDate } from '../lib/format';
import { useTitle } from '../lib/useTitle';
import { useShell } from '../app/shellContext';
import { NextActionButton, StageSelect, TenderStatus } from './shared/TenderBits';
import { msg, tx } from '../lib/i18n';
import './screens.css';

const BOARD_STAGES = ['new', 'reviewing', 'preparing', 'submitted'];
const DONE_STAGES = ['won', 'lost', 'cancelled', 'dropped'];
const STAGE_HINT = {
  new: msg('Tenders you add start here.'),
  reviewing: msg('Move a tender here while you check if you qualify.'),
  preparing: msg('Move a tender here while you prepare the bid.'),
  submitted: msg('Move a tender here after you submit it on the portal.'),
  won: msg('Tenders you won.'),
  lost: msg('Tenders you lost.'),
  cancelled: msg('Tenders the department cancelled.'),
  dropped: msg('Tenders you decided not to bid.'),
};

const SORTS = {
  closing: (a, b) => (a.closingAt ? new Date(a.closingAt) : Infinity) - (b.closingAt ? new Date(b.closingAt) : Infinity),
  added: (a, b) => new Date(b.createdAt || 0) - new Date(a.createdAt || 0),
  value: (a, b) => (b.value || 0) - (a.value || 0),
};

export default function Tenders() {
  useTitle(tx('My tenders'));
  const tenders = useTenders();
  const { openAddTender } = useShell();
  const can = useCan();
  const [params, setParams] = useSearchParams();
  const view = params.get('view') || (typeof window !== 'undefined' && window.innerWidth < 768 ? 'list' : 'board');
  const [q, setQ] = useState('');
  const [sort, setSort] = useState('closing');
  const [showDone, setShowDone] = useState(false);

  const setView = (v) => {
    const next = new URLSearchParams(params);
    next.set('view', v);
    setParams(next, { replace: true });
  };

  const list = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return (tenders.data || [])
      .filter((t) => !needle || [t.title, t.authority, t.refNo].some((x) => x?.toLowerCase().includes(needle)))
      .sort(SORTS[sort]);
  }, [tenders.data, q, sort]);

  if (tenders.isLoading) {
    return <div className="page"><SkeletonList rows={4} /></div>;
  }
  if (tenders.isError) return <div className="page"><ErrorState error={tenders.error} onRetry={tenders.refetch} /></div>;

  const all = tenders.data || [];
  const doneCount = all.filter((t) => DONE_STAGES.includes(t.stage)).length;

  return (
    <div className="page page-wide">
      <div className="page-head">
        <div>
          <p>{all.length ? tx(doneCount ? '{open} in progress, {done} closed out.' : '{open} in progress.', { open: all.length - doneCount, done: doneCount }) : tx('Tenders you add show up here.')}</p>
        </div>
      </div>

      {all.length === 0 ? (
        <EmptyState
          icon={FolderKanban}
          title={tx('No tenders yet')}
          actions={<>{can.edit && <Button variant="primary" icon={Plus} onClick={openAddTender}>{tx('Upload a tender')}</Button>}<Button as={Link} to="/find" icon={Search}>{tx('Pick an open tender')}</Button></>}
        >
          {tx('Upload the tender document (NIT) you are working on. We read it, list every eligibility clause with its page, and check it against your company papers.')}
        </EmptyState>
      ) : (
        <div className="stack">
          <div className="filters">
            <div className="input-affix">
              <Search aria-hidden="true" />
              <input className="input" type="search" placeholder={tx('Search my tenders')} aria-label={tx('Search my tenders')} value={q} onChange={(e) => setQ(e.target.value)} />
            </div>
            <select className="select" aria-label={tx('Sort')} value={sort} onChange={(e) => setSort(e.target.value)}>
              <option value="closing">{tx('Closing soonest')}</option>
              <option value="added">{tx('Recently added')}</option>
              <option value="value">{tx('Highest value')}</option>
            </select>
            <div className="grow" />
            <div className="view-toggle" role="group" aria-label={tx('View')}>
              <button type="button" aria-pressed={view === 'board'} onClick={() => setView('board')}><Columns3 aria-hidden="true" />{tx('Board')}</button>
              <button type="button" aria-pressed={view === 'list'} onClick={() => setView('list')}><List aria-hidden="true" />{tx('List')}</button>
            </div>
          </div>

          {view === 'board' ? <Board list={list} showDone={showDone} /> : <ListView list={list} showDone={showDone} />}

          {doneCount > 0 && (
            <button type="button" className="link-btn" onClick={() => setShowDone(!showDone)} aria-expanded={showDone}>
              {showDone ? tx('Hide finished tenders') : tx('Show finished tenders ({doneCount})', { doneCount })}
            </button>
          )}
        </div>
      )}
    </div>
  );
}

function Board({ list, showDone }) {
  const stages = showDone ? [...BOARD_STAGES, ...DONE_STAGES] : BOARD_STAGES;
  return (
    <div className="board">
      {stages.map((id) => {
        const items = list.filter((t) => t.stage === id);
        const label = tx(BID_STAGES.find((s) => s.id === id).label);
        return (
          <section key={id} className="col" aria-label={`${label}: ${items.length}`}>
            <div className="col-head">
              <span>{label}</span>
              <span className="faint">{items.length}</span>
            </div>
            {items.length === 0 && <p className="col-empty">{tx(STAGE_HINT[id])}</p>}
            {items.map((t) => (
              <div key={t.id} className="card">
                <Link to={`/tenders/${t.id}/overview`} className="t-title">{t.title}</Link>
                <div className="t-meta">
                  <Countdown at={t.closingAt} />
                  <Money value={t.value} fallback="" />
                </div>
                <div className="card-foot">
                  <TenderStatus tender={t} />
                  {!t.failed && !t.needsLanguage && !t.notRead && <StageSelect tender={t} compact />}
                </div>
                {!DONE_STAGES.includes(t.stage) && closingInfo(t.closingAt).tone !== 'closed' && (
                  <NextActionButton tender={t} size="sm" variant="secondary" />
                )}
              </div>
            ))}
          </section>
        );
      })}
    </div>
  );
}

function ListView({ list, showDone }) {
  const rows = showDone ? list : list.filter((t) => !DONE_STAGES.includes(t.stage));
  if (!rows.length) return <p className="muted">{tx('No tenders match.')}</p>;
  return (
    <div className="panel table-wrap">
      <table className="table tender-table">
        <thead>
          <tr>
            <th scope="col">{tx('Tender')}</th>
            <th scope="col">{tx('Closes')}</th>
            <th scope="col" className="num">{tx('Value')}</th>
            <th scope="col">{tx('Status')}</th>
            <th scope="col">{tx('Stage')}</th>
            <th scope="col"><span className="visually-hidden">{tx('Next step')}</span></th>
          </tr>
        </thead>
        <tbody>
          {rows.map((t) => (
            <tr key={t.id}>
              <td>
                <Link to={`/tenders/${t.id}/overview`} className="strong">{t.title}</Link>
                <div className="xsmall faint">{[t.authority, t.refNo].filter(Boolean).join(' · ') || tx('Added {createdAt}', { createdAt: formatDate(t.createdAt) })}</div>
              </td>
              <td data-label={tx('Closes')}><Countdown at={t.closingAt} /></td>
              <td className="num" data-label={tx('Value')}><Money value={t.value} fallback="—" /></td>
              <td data-label={tx('Status')}><TenderStatus tender={t} /></td>
              <td data-label={tx('Stage')}><StageSelect tender={t} /></td>
              <td>{!DONE_STAGES.includes(t.stage) && <NextActionButton tender={t} size="sm" variant="ghost" />}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
