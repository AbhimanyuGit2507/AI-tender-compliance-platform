import { Link, Navigate, useParams } from 'react-router-dom';
import { Button, ErrorState, Meter, Notice, SkeletonList, TabList } from '../ui';
import { useVault } from '../data/hooks';
import { usePendingFacts } from '../data/verdict';
import { useCan } from '../data/platform';
import { msg, tx, txCount } from '../lib/i18n';
import { useTitle } from '../lib/useTitle';
import Details from './company/Details';
import Finances from './company/Finances';
import Works from './company/Works';
import Documents from './company/Documents';
import Letterhead from './company/Letterhead';
import { ConfirmList } from './company/ConfirmList';
import { PapersDrop } from './company/PapersDrop';
import './company/company.css';

const SECTIONS = [
  { id: 'details', label: msg('Details'), Component: Details },
  { id: 'finances', label: msg('Finances'), Component: Finances },
  { id: 'works', label: msg('Completed works'), Component: Works },
  { id: 'documents', label: msg('Documents'), Component: Documents },
  { id: 'letterhead', label: msg('Letterhead'), Component: Letterhead },
];

/** What eligibility checks still need from the profile. */
function profileGaps(v) {
  const gaps = [];
  if ((v.turnovers || []).filter((t) => Number(t.value_inr) > 0).length < 3) gaps.push({ label: tx('turnover for 3 years'), to: 'finances' });
  if (!(v.projects || []).length) gaps.push({ label: tx('1 completed work'), to: 'works' });
  if (!Number(v.net_worth) && !Number(v.solvency_inr)) gaps.push({ label: tx('net worth or solvency'), to: 'finances' });
  if (!v.gstin || !v.pan) gaps.push({ label: tx('GSTIN and PAN'), to: 'details' });
  return gaps;
}

function Completeness({ vault }) {
  const pct = Math.round(Number(vault.profile_completeness_pct) || 0);
  const gaps = profileGaps(vault);
  return (
    <div className="co-complete">
      <div className="row-between">
        <span className="strong small">{tx('Profile {pct}% complete', { pct })}</span>
      </div>
      <Meter value={pct} label={tx('Profile {pct}% complete', { pct })} />
      <p className="small muted">
        {gaps.length ? tx('Eligibility checks need: {gaps}. Add them to see which tenders you qualify for.', {
          gaps: (
            <>
              {gaps.map((g, i) => (
                <span key={g.label}>
                  {i > 0 && ', '}
                  <Link to={`/company/${g.to}`}>{g.label}</Link>
                </span>
              ))}
            </>
          ),
        }) : tx('Eligibility checks have what they need from your profile. Keep documents up to date before they expire.')}
      </p>
    </div>
  );
}

/** On the other sections one line is enough; the list itself is under Details. */
function ToConfirm() {
  const pending = usePendingFacts();
  const count = Array.isArray(pending.data) ? pending.data.length : 0;
  if (!count) return null;
  return (
    <Notice action={<Button as={Link} to="/company/details" size="sm">{tx('Check them')}</Button>}>
      {tx(count === 1 ? '{count} from your papers is waiting for you to confirm.' : '{count} from your papers are waiting for you to confirm.', { count: txCount(count, 'detail') })}
    </Notice>
  );
}

export default function Company() {
  const { section } = useParams();
  const vault = useVault();
  const can = useCan();
  const current = SECTIONS.find((s) => s.id === section);
  useTitle(current ? `${tx('Company')} · ${tx(current.label)}` : tx('Company'));

  if (!current) return <Navigate to="/company/details" replace />;
  const { Component } = current;

  return (
    <div className="page co-page">
      <div className="page-head">
        <div className="stack-sm grow">
          <p>{tx('Add your papers once. Every tender check and bid file uses them.')}</p>
        </div>
      </div>

      {vault.isLoading ? (
        <SkeletonList rows={4} />
      ) : vault.isError ? (
        <ErrorState title={tx('Your company profile didn’t load.')} error={vault.error} onRetry={vault.refetch} />
      ) : (
        <div className="stack">
          <Completeness vault={vault.data || {}} />
          <TabList label={tx('Company sections')}>
            {SECTIONS.map((s) => (
              <Link
                key={s.id}
                to={`/company/${s.id}`}
                role="tab"
                id={`co-tab-${s.id}`}
                aria-selected={s.id === current.id}
                aria-controls="co-panel"
                tabIndex={s.id === current.id ? 0 : -1}
                className="tab"
              >
                {tx(s.label)}
              </Link>
            ))}
          </TabList>
          <section id="co-panel" role="tabpanel" aria-labelledby={`co-tab-${current.id}`} className="stack">
            {can.edit && (current.id === 'details' || current.id === 'documents') && <PapersDrop />}
            {can.edit && (current.id === 'details' ? <ConfirmList /> : <ToConfirm />)}
            <Component vault={vault.data || {}} />
          </section>
        </div>
      )}
    </div>
  );
}
