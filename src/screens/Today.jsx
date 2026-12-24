import { Link } from 'react-router-dom';
import { Check, AlertCircle, AlertTriangle, FileWarning, Languages, Plus, Search, Building2, MapPin, Landmark } from 'lucide-react';
import { Button, Countdown, EmptyState, ErrorState, Money, SkeletonList } from '../ui';
import { useCredits, useDiscoveryFeed, useTenders, useVault } from '../data/hooks';
import { closingInfo, formatDate, formatINRShort, pluralize, titleCaseSlug } from '../lib/format';
import { useTitle } from '../lib/useTitle';
import { useInstrumentSummary } from '../data/phase2';
import { useShell } from '../app/shellContext';
import { NextActionButton, TenderStatus } from './shared/TenderBits';
import './screens.css';

const ACTIVE = ['new', 'reviewing', 'preparing'];

function setupSteps(vault, tenders) {
  const v = vault || {};
  return [
    { label: 'Add company details (name, GSTIN, PAN)', done: Boolean(v.company_name && v.gstin && v.pan), to: '/company/details' },
    { label: 'Add turnover for the last 3 years', done: (v.turnovers || []).length >= 3, to: '/company/finances' },
    { label: 'Add at least one completed work', done: (v.projects || []).length >= 1, to: '/company/works' },
    { label: 'Add your first tender', done: (tenders || []).length >= 1, to: null },
  ];
}

export default function Today() {
  useTitle('Today');
  const tenders = useTenders();
  const vault = useVault();
  const credits = useCredits();
  const instruments = useInstrumentSummary();
  const { openAddTender } = useShell();

  if (tenders.isLoading || vault.isLoading) {
    return (
        <div className="page">
                <SkeletonList rows={4} />
      </div>
    );
  }
  if (tenders.isError) return <div className="page"><ErrorState error={tenders.error} onRetry={tenders.refetch} /></div>;

  const list = tenders.data || [];
  const steps = setupSteps(vault.data, list);
  const doneCount = steps.filter((s) => s.done).length;

  const open = list
    .filter((t) => ACTIVE.includes(t.stage) && !t.failed && !t.needsLanguage && closingInfo(t.closingAt).tone !== 'closed')
    .sort((a, b) => (a.closingAt ? new Date(a.closingAt) : Infinity) - (b.closingAt ? new Date(b.closingAt) : Infinity));
  const closingSoon = open.slice(0, 6);

  const LETTER = { first_request: 'Ask for it back', reminder: 'Send a reminder', escalation: 'Escalate' };
  const attention = [
    ...(instruments.data?.stuck?.items || [])
      .filter((i) => LETTER[i.next_letter] && (i.overdue || i.days_waiting >= 30))
      .map((i) => ({
        key: `e-${i.id}`,
        tone: 'warn',
        icon: Landmark,
        title: `${formatINRShort(i.amount_inr)} ${i.kind === 'emd' ? 'EMD' : 'guarantee'} not returned`,
        body: `${i.tender_title || i.authority || 'Tender'}. Waiting ${pluralize(i.days_waiting, 'day')}${i.due_on ? `, due back ${formatDate(i.due_on)}` : ''}.`,
        to: '/instruments',
        cta: LETTER[i.next_letter],
      })),
    ...list.filter((t) => t.needsLanguage).map((t) => ({
      key: `l-${t.id}`,
      tone: 'warn',
      icon: Languages,
      title: `“${t.title}” is waiting for you`,
      body: 'The notice is in another language. Choose how we should read it.',
      to: `/tenders/${t.id}/overview`,
      cta: 'Choose',
    })),
    ...list.filter((t) => t.failed).map((t) => ({
      key: `f-${t.id}`,
      tone: 'fail',
      icon: AlertCircle,
      title: `We couldn’t read “${t.title}”`,
      body: t.failureReason || 'Upload the tender document again.',
      to: `/tenders/${t.id}/overview`,
      cta: 'Open',
    })),
    ...list
      .filter((t) => ACTIVE.includes(t.stage) && t.unlocked.includes('eligibility') && t.verdict === 'NOT_ELIGIBLE' && t.blockers.length)
      .map((t) => ({
        key: `b-${t.id}`,
        tone: 'warn',
        icon: AlertTriangle,
        title: `“${t.title}” has a blocker`,
        body: t.blockers[0],
        to: `/tenders/${t.id}/eligibility`,
        cta: 'See fix',
      })),
    ...(vault.data?.documents || [])
      .filter((d) => {
        const info = closingInfo(d.expiry_date);
        return d.expiry_date && (info.tone === 'closed' || (info.days !== null && info.days <= 30));
      })
      .map((d) => ({
        key: `d-${d.id}`,
        tone: 'warn',
        icon: FileWarning,
        title: `${d.doc_type || d.filename} ${closingInfo(d.expiry_date).tone === 'closed' ? 'has expired' : 'expires soon'}`,
        body: `Valid until ${formatDate(d.expiry_date)}. Upload the renewed copy before your next bid.`,
        to: '/company/documents',
        cta: 'Update',
      })),
  ];

  const balance = credits.data?.balance;
  const readCost = credits.data?.costs.read || 15;

  // What to act on comes first. Setup leads only until the first tender is added.
  const setup = doneCount < steps.length && (
    <section className="panel" aria-labelledby="setup-h">
      <div className="panel-head">
        <h2 id="setup-h">Get ready to check eligibility</h2>
        <span className="small muted">{doneCount} of {steps.length} done</span>
      </div>
      <ol className="setup-list">
        {steps.map((s) => (
          <li key={s.label} className={`setup-item${s.done ? ' done' : ''}`}>
            <span className="setup-check" aria-hidden="true">{s.done && <Check />}</span>
            <span className="setup-label grow">{s.label}<span className="visually-hidden">{s.done ? ' (done)' : ''}</span></span>
            {!s.done && (s.to
              ? <Button as={Link} to={s.to} size="sm">Add</Button>
              : <Button size="sm" onClick={openAddTender}>Add</Button>)}
          </li>
        ))}
      </ol>
    </section>
  );

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <p>{open.length ? `${pluralize(open.length, 'tender')} still open.` : 'No open tenders yet. Add one to start.'}</p>
        </div>
        <Button as={Link} to="/find" icon={Search}>Find tenders</Button>
      </div>

      <div className="today-grid">
        <div className="stack">
          {list.length === 0 && setup}

          {attention.length > 0 && (
            <section className="panel" aria-labelledby="attn-h">
              <div className="panel-head"><h2 id="attn-h">Needs attention</h2></div>
              <div className="ledger">
                {attention.map((a) => (
                  <div key={a.key} className={`attention-item ${a.tone}`}>
                    <a.icon aria-hidden="true" />
                    <div className="grow">
                      <p className="strong">{a.title}</p>
                      <p className="small muted">{a.body}</p>
                    </div>
                    <Button as={Link} to={a.to} size="sm">{a.cta}</Button>
                  </div>
                ))}
              </div>
            </section>
          )}

          <section className="panel" aria-labelledby="closing-h">
            <div className="panel-head">
              <h2 id="closing-h">Closing soon</h2>
              <Link to="/tenders" className="link-btn">All my tenders</Link>
            </div>
            {closingSoon.length === 0 ? (
              <div className="panel-body">
                <EmptyState
                  title="No open tenders yet"
                  actions={<><Button variant="primary" icon={Plus} onClick={openAddTender}>Upload a tender</Button><Button as={Link} to="/find" icon={Search}>Pick an open tender</Button></>}
                >
                  Add the tender document (NIT) you are working on, or pick one from today’s open tenders.
                </EmptyState>
              </div>
            ) : (
              <div className="ledger">
                {closingSoon.map((t) => (
                  <div key={t.id} className="t-row">
                    <div>
                      <Link to={`/tenders/${t.id}/overview`} className="t-title">{t.title}</Link>
                      <div className="t-meta">
                        <Countdown at={t.closingAt} />
                        {t.authority && <span><Building2 aria-hidden="true" />{t.authority}</span>}
                        <span><Money value={t.value} fallback="Value not found" /></span>
                      </div>
                    </div>
                    <div className="t-side">
                      <TenderStatus tender={t} />
                      <NextActionButton tender={t} size="sm" variant="secondary" />
                    </div>
                  </div>
                ))}
              </div>
            )}
          </section>

          {list.length > 0 && setup}
        </div>

        <aside className="stack">
          <section className="panel panel-pad stack-sm" aria-labelledby="credits-h">
            <h2 id="credits-h" className="label-h">Credits</h2>
            <p className="balance">{typeof balance === 'number' ? balance.toLocaleString('en-IN') : '…'}</p>
            <p className="small muted">
              {typeof balance === 'number' && `Enough to read about ${pluralize(Math.floor(balance / readCost), 'tender')}.`}
              {credits.data?.dailyFreeAvailable && ' Your free read for today is available.'}
            </p>
            <Button as={Link} to="/billing" size="sm">Buy credits</Button>
          </section>
          <MoneyLocked />
          <BidRecord list={list} />
          <NewMatches />
        </aside>
      </div>
    </div>
  );
}

function NewMatches() {
  const feed = useDiscoveryFeed({ category: 'works', sort: 'newest' });
  if (feed.isError || feed.isLoading) return null;
  const items = (feed.data?.pages?.[0]?.feed || []).slice(0, 5);
  if (!items.length) return null;
  return (
    <section className="panel" aria-labelledby="matches-h">
      <div className="panel-head">
        <h2 id="matches-h">New open tenders</h2>
        <Link to="/find" className="link-btn">See all</Link>
      </div>
      <div className="ledger">
        {items.map((t) => (
          <Link key={t.external_id} to={`/find?q=${encodeURIComponent(t.portal_tender_id || t.title)}`} className="t-row t-row-single">
            <span className="t-title small">{t.title}</span>
            <span className="t-meta">
              <Countdown at={t.closing_at} />
              {t.state && <span><MapPin aria-hidden="true" />{titleCaseSlug(t.state)}</span>}
              <Money value={t.estimated_value_inr} fallback="" />
            </span>
          </Link>
        ))}
      </div>
      <p className="small faint panel-body">Browsing is free. Reading a tender uses credits.</p>
    </section>
  );
}

/** Win rate and average distance from L1, from results the user recorded. */
function BidRecord({ list }) {
  const done = list.filter((t) => ['won', 'lost'].includes(t.stage));
  if (!done.length) return null;
  const won = done.filter((t) => t.stage === 'won').length;
  const gaps = done
    .filter((t) => t.stage === 'lost' && t.outcome?.our_quote_inr && t.outcome?.winning_quote_inr)
    .map((t) => ((t.outcome.our_quote_inr - t.outcome.winning_quote_inr) / t.outcome.winning_quote_inr) * 100);
  const avgGap = gaps.length ? gaps.reduce((a, b) => a + b, 0) / gaps.length : null;
  return (
    <section className="panel panel-pad stack-sm" aria-labelledby="record-h">
      <h2 id="record-h" className="label-h">Your bid record</h2>
      <dl className="record">
        <div><dt>Won</dt><dd>{won}</dd></div>
        <div><dt>Lost</dt><dd>{done.length - won}</dd></div>
        <div><dt>Win rate</dt><dd>{Math.round((won / done.length) * 100)}%</dd></div>
      </dl>
      {avgGap !== null && (
        <p className="small muted">
          When you lost, you were on average {Math.abs(avgGap).toFixed(1)}% {avgGap >= 0 ? 'above' : 'below'} L1 ({gaps.length} {gaps.length === 1 ? 'tender' : 'tenders'} with prices recorded).
        </p>
      )}
    </section>
  );
}

/** EMD and guarantees still with departments. Hidden until the user records one. */
function MoneyLocked() {
  const q = useInstrumentSummary();
  const d = q.data;
  if (q.isError || !d || !(d.count_active > 0 || d.refund_due_inr > 0)) return null;
  return (
    <section className="panel panel-pad stack-sm" aria-labelledby="locked-h">
      <h2 id="locked-h" className="label-h">EMD and guarantees</h2>
      <p className="balance">{formatINRShort(d.locked_inr) || '₹0'}</p>
      <p className="small muted">
        Locked with departments.
        {d.refund_due_inr > 0 && <> <span className="text-warn strong">{formatINRShort(d.refund_due_inr)} refund due.</span></>}
        {d.expiring_30d?.length > 0 && ` ${pluralize(d.expiring_30d.length, 'guarantee')} expiring in 30 days.`}
      </p>
      <Button as={Link} to="/instruments" size="sm">Open ledger</Button>
    </section>
  );
}
