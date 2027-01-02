import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Check, AlertCircle, AlertTriangle, FileWarning, Gift, Languages, Plus, Search, Building2, MapPin, Landmark } from 'lucide-react';
import { Button, Countdown, EmptyState, ErrorState, Money, SkeletonList } from '../ui';
import { useCredits, useDiscoveryFeed, useTenders, useUpdateVault, useVault } from '../data/hooks';
import { useCan } from '../data/platform';
import { closingInfo, formatDate, formatINRShort, titleCaseSlug } from '../lib/format';
import { useTitle } from '../lib/useTitle';
import { useInstrumentSummary, useSavedSearches } from '../data/phase2';
import { useShell } from '../app/shellContext';
import { useAuth } from '../context/AuthContext';
import { PapersDrop, paperKind } from './company/PapersDrop';
import { NextActionButton, TenderStatus } from './shared/TenderBits';
import { tx, txCount } from '../lib/i18n';
import './company/company.css';
import './screens.css';

const ACTIVE = ['new', 'reviewing', 'preparing'];

/** The shortest way to a first answer: a tender, then the papers it is checked against. */
function setupSteps(vault, tenders, alerts) {
  const v = vault || {};
  // What we could not load is left out, so the list never asks for something that is done.
  const byHand = [
    { label: tx('Add company details (name, GSTIN, PAN)'), done: Boolean(v.company_name && v.gstin && v.pan), to: '/company/details' },
    { label: tx('Add turnover for the last 3 years'), done: (v.turnovers || []).length >= 3, to: '/company/finances' },
    { label: tx('Add at least one completed work'), done: (v.projects || []).length >= 1, to: '/company/works' },
  ].filter((p) => !p.done);
  return [
    ...(!vault || v.company_name ? [] : [{ key: 'name', label: tx('Tell us your company name'), done: false }]),
    { label: tx('Add your first tender'), done: (tenders || []).length >= 1, to: null },
    ...(vault ? [{ key: 'papers', label: tx('Add your company papers'), done: !byHand.length, byHand }] : []),
    ...(alerts ? [{ label: tx('Set a tender alert'), done: alerts.length >= 1, to: '/alerts' }] : []),
  ];
}

export default function Today() {
  useTitle(tx('Today'));
  const tenders = useTenders();
  const vault = useVault();
  const credits = useCredits();
  const alerts = useSavedSearches();
  const instruments = useInstrumentSummary();
  const { openAddTender } = useShell();
  const can = useCan();

  if (tenders.isLoading || vault.isLoading) {
    return (
        <div className="page">
                <SkeletonList rows={4} />
      </div>
    );
  }
  if (tenders.isError) return <div className="page"><ErrorState error={tenders.error} onRetry={tenders.refetch} /></div>;

  const list = tenders.data || [];
  const steps = setupSteps(vault.data, list, alerts.data);
  const doneCount = steps.filter((s) => s.done).length;

  const open = list
    .filter((t) => ACTIVE.includes(t.stage) && !t.failed && !t.needsLanguage && closingInfo(t.closingAt).tone !== 'closed')
    .sort((a, b) => (a.closingAt ? new Date(a.closingAt) : Infinity) - (b.closingAt ? new Date(b.closingAt) : Infinity));
  const closingSoon = open.slice(0, 6);

  const LETTER = { first_request: tx('Ask for it back'), reminder: tx('Send a reminder'), escalation: tx('Escalate') };
  const attention = [
    ...(credits.data?.welcomeWaiting ? [{
      key: 'welcome',
      tone: 'info',
      icon: Gift,
      title: tx('{credits} free credits are waiting for you', { credits: credits.data.welcomeWaiting }),
      body: tx('Confirm your email with a code to add them.'),
      to: '/billing',
      cta: tx('Confirm email'),
    }] : []),
    ...(instruments.data?.stuck?.items || [])
      .filter((i) => LETTER[i.next_letter] && (i.overdue || i.days_waiting >= 30))
      .map((i) => ({
        key: `e-${i.id}`,
        tone: 'warn',
        icon: Landmark,
        title: tx(i.kind === 'emd' ? 'EMD of {amount} not returned' : 'Guarantee of {amount} not returned', { amount: formatINRShort(i.amount_inr) }),
        body: `${i.tender_title || i.authority || tx('Tender')}. ${tx('Waiting {days}.', { days: txCount(i.days_waiting, 'day') })}${i.due_on ? ` ${tx('Due back {date}.', { date: formatDate(i.due_on) })}` : ''}`,
        to: '/instruments',
        cta: LETTER[i.next_letter],
      })),
    ...list.filter((t) => t.needsLanguage).map((t) => ({
      key: `l-${t.id}`,
      tone: 'warn',
      icon: Languages,
      title: tx('“{title}” is waiting for you', { title: t.title }),
      body: tx('The notice is in another language. Choose how we should read it.'),
      to: `/tenders/${t.id}/overview`,
      cta: tx('Choose'),
    })),
    ...list.filter((t) => t.failed).map((t) => ({
      key: `f-${t.id}`,
      tone: 'fail',
      icon: AlertCircle,
      title: tx('We couldn’t read “{title}”', { title: t.title }),
      body: t.failureReason || tx('Upload the tender document again.'),
      to: `/tenders/${t.id}/overview`,
      cta: tx('Open'),
    })),
    ...list
      .filter((t) => ACTIVE.includes(t.stage) && t.unlocked.includes('eligibility') && t.verdict === 'NOT_ELIGIBLE' && t.blockers.length)
      .map((t) => ({
        key: `b-${t.id}`,
        tone: 'warn',
        icon: AlertTriangle,
        title: tx('“{title}” has a blocker', { title: t.title }),
        body: t.blockers[0],
        to: `/tenders/${t.id}/eligibility`,
        cta: tx('See fix'),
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
        title: tx(closingInfo(d.expiry_date).tone === 'closed' ? '{paper} has expired' : '{paper} expires soon', { paper: d.doc_type && d.doc_type !== 'custom' ? paperKind(d.doc_type) : d.filename }),
        body: tx('Valid until {expiry_date}. Upload the renewed copy before your next bid.', { expiry_date: formatDate(d.expiry_date) }),
        to: '/company/documents',
        cta: tx('Update'),
      })),
  ];

  const balance = credits.data?.balance;
  const readCost = credits.data?.costs.read || 15;

  // What to act on comes first. Setup leads only until the first tender is added.
  const setup = can.edit && doneCount < steps.length && (
    <section className="panel" aria-labelledby="setup-h">
      <div className="panel-head">
        <h2 id="setup-h">{tx('Get ready to check eligibility')}</h2>
        <span className="small muted">{tx('{doneCount} of {steps} done', { doneCount, steps: steps.length })}</span>
      </div>
      <ol className="setup-list">
        {steps.map((s) => (
          <li key={s.label} className={`setup-item${s.done ? ' done' : ''}`}>
            <span className="setup-check" aria-hidden="true">{s.done && <Check />}</span>
            <span className="setup-label grow">{s.label}<span className="visually-hidden">{s.done ? tx(' (done)') : ''}</span></span>
            {!s.done && !s.key && (s.to
              ? <Button as={Link} to={s.to} size="sm">{tx('Add')}</Button>
              : <Button size="sm" onClick={openAddTender}>{tx('Add')}</Button>)}
            {s.key === 'name' && <NameCompany />}
            {s.key === 'papers' && !s.done && (
              <div className="setup-body stack-sm">
                <PapersDrop showCheckLink />
                <p className="small muted">
                  {tx('Or type them in:')}{' '}
                  {s.byHand.map((p, i) => <span key={p.to}>{i > 0 && ' · '}<Link to={p.to}>{p.label}</Link></span>)}
                </p>
              </div>
            )}
          </li>
        ))}
      </ol>
    </section>
  );

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <p>{open.length ? tx('{count} still open.', { count: txCount(open.length, 'tender') }) : tx('No open tenders yet. Add one to start.')}</p>
        </div>
        <Button as={Link} to="/find" icon={Search}>{tx('Find tenders')}</Button>
      </div>

      <div className="today-grid">
        <div className="stack">
          {list.length === 0 && setup}

          {attention.length > 0 && (
            <section className="panel" aria-labelledby="attn-h">
              <div className="panel-head"><h2 id="attn-h">{tx('Needs attention')}</h2></div>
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
              <h2 id="closing-h">{tx('Closing soon')}</h2>
              <Link to="/tenders" className="link-btn">{tx('All my tenders')}</Link>
            </div>
            {closingSoon.length === 0 ? (
              <div className="panel-body">
                <EmptyState
                  title={tx('No open tenders yet')}
                  actions={<>{can.edit && <Button variant="primary" icon={Plus} onClick={openAddTender}>{tx('Upload a tender')}</Button>}<Button as={Link} to="/find" icon={Search}>{tx('Pick an open tender')}</Button></>}
                >
                  {tx('Add the tender document (NIT) you are working on, or pick one from today’s open tenders.')}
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
                        <span><Money value={t.value} fallback={tx('Value not found')} /></span>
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
            <h2 id="credits-h" className="label-h">{tx('Credits')}</h2>
            <p className="balance">{typeof balance === 'number' ? balance.toLocaleString('en-IN') : '…'}</p>
            <p className="small muted">
              {typeof balance === 'number' && (balance < readCost
                ? tx('Reading a tender takes {n} credits.', { n: readCost })
                : tx('Enough to read about {count}.', { count: txCount(Math.floor(balance / readCost), 'tender') }))}
              {credits.data?.dailyFreeAvailable && tx(' Your free read for today is available.')}
            </p>
            <Button as={Link} to="/billing" size="sm">{tx('Buy credits')}</Button>
          </section>
          <MoneyLocked />
          <BidRecord list={list} />
          <NewMatches />
        </aside>
      </div>
    </div>
  );
}

/** Bid papers carry this name, so it is asked for and never guessed. */
function NameCompany() {
  const [name, setName] = useState('');
  const save = useUpdateVault();
  const { refreshUser } = useAuth();
  const submit = (e) => {
    e.preventDefault();
    if (name.trim()) save.mutate({ company_name: name.trim() }, { onSuccess: () => refreshUser?.() });
  };
  return (
    <form className="setup-body row" onSubmit={submit}>
      <input className="input grow" aria-label={tx('Company name')} placeholder={tx('As on your GST certificate')} autoComplete="organization" maxLength={200} value={name} onChange={(e) => setName(e.target.value)} />
      <Button type="submit" variant="primary" loading={save.isPending} disabled={!name.trim()}>{tx('Save')}</Button>
      {save.isError && <span className="field-error" role="alert">{save.error.message}</span>}
    </form>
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
        <h2 id="matches-h">{tx('New open tenders')}</h2>
        <Link to="/find" className="link-btn">{tx('See all')}</Link>
      </div>
      <div className="ledger">
        {items.map((t) => (
          <Link key={t.external_id} to={`/find/${encodeURIComponent(t.external_id)}`} className="t-row t-row-single">
            <span className="t-title small">{t.title}</span>
            <span className="t-meta">
              <Countdown at={t.closing_at} />
              {t.state && <span><MapPin aria-hidden="true" />{titleCaseSlug(t.state)}</span>}
              <Money value={t.estimated_value_inr} fallback="" />
            </span>
          </Link>
        ))}
      </div>
      <p className="small faint panel-body">{tx('Browsing is free. Reading a tender uses credits.')}</p>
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
      <h2 id="record-h" className="label-h">{tx('Your bid record')}</h2>
      <dl className="record">
        <div><dt>{tx('Won')}</dt><dd>{won}</dd></div>
        <div><dt>{tx('Lost')}</dt><dd>{done.length - won}</dd></div>
        <div><dt>{tx('Win rate')}</dt><dd>{Math.round((won / done.length) * 100)}%</dd></div>
      </dl>
      {avgGap !== null && (
        <p className="small muted">
          {tx(avgGap >= 0 ? 'When you lost, you were on average {gap}% above L1 ({tenders} with prices recorded).' : 'When you lost, you were on average {gap}% below L1 ({tenders} with prices recorded).', { gap: Math.abs(avgGap).toFixed(1), tenders: txCount(gaps.length, 'tender') })}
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
      <h2 id="locked-h" className="label-h">{tx('EMD and guarantees')}</h2>
      <p className="balance">{formatINRShort(d.locked_inr) || '₹0'}</p>
      <p className="small muted">
        {tx('Locked with departments.')}
        {d.refund_due_inr > 0 && <> <span className="text-warn strong">{tx('{refund_due_inr} refund due.', { refund_due_inr: formatINRShort(d.refund_due_inr) })}</span></>}
        {d.expiring_30d?.length > 0 && tx(' {count} expiring in 30 days.', { count: txCount(d.expiring_30d.length, 'guarantee') })}
      </p>
      <Button as={Link} to="/instruments" size="sm">{tx('Open ledger')}</Button>
    </section>
  );
}
