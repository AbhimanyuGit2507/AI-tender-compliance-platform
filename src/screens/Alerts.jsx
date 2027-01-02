import { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { BellPlus, BellRing, Mail, MessageCircle, Pencil, Search, Trash2 } from 'lucide-react';
import { Badge, Button, Countdown, Dialog, EmptyState, ErrorState, IconButton, Notice, SkeletonList, useToast } from '../ui';
import { useDeleteSearch, useSavedSearches } from '../data/phase2';
import { useAlertIdeas, useFollow, useMessagePrefs, useWatches } from '../data/messages';
import { useCan } from '../data/platform';
import { FREQUENCIES, describe, toFind } from '../lib/alerts';
import { formatDate, formatINRShort, formatRelative } from '../lib/format';
import { msg, tx, txCount } from '../lib/i18n';
import { useTitle } from '../lib/useTitle';
import { AlertEditor } from './alerts/AlertEditor';
import './screens.css';
import './platform.css';

const BECAUSE = {
  'your completed works': msg('your completed works'), 'tenders you opened': msg('tenders you opened'),
  'your state': msg('your state'), 'your turnover': msg('your turnover'),
};
const PROBLEM = {
  bounced: msg('Our emails to {email} come back. Ask us to try again once the mailbox works, or use WhatsApp.'),
  complained: msg('Our email to {email} was marked as spam, so we stopped writing. Contact us if you want alerts again.'),
};

export default function Alerts() {
  useTitle(tx('Tender alerts'));
  const searches = useSavedSearches();
  const ideas = useAlertIdeas();
  const prefs = useMessagePrefs().data;
  const can = useCan();
  const [params, setParams] = useSearchParams();
  const [draft, setDraft] = useState(null); // {} for a new one, or an idea
  const items = searches.data || [];
  const wanted = params.get('edit');
  const editing = wanted === 'new' ? {} : wanted ? items.find((s) => s.id === wanted) : draft;
  const close = () => { setDraft(null); if (params.has('edit')) setParams({}, { replace: true }); };
  const plan = ideas.data?.plan; // what the pack or pass gives; an older server does not send it
  const running = ideas.data?.running; // null: a pack or pass; 1: the first alert only
  const waits = (s, i) => (plan ? !plan.running.includes(s.id) : running !== null && running !== undefined && i >= running);
  const suggested = (can.edit && ideas.data?.ideas) || [];
  const unknown = wanted && !editing && searches.isSuccess && !searches.isFetching;
  const off = prefs && !prefs.streams.tender_alerts.email && !(prefs.streams.tender_alerts.whatsapp && prefs.whatsapp.on);

  return (
    <div className="page page-narrow">
      <div className="page-head">
        <p className="grow">{tx('Say what you do once. New tenders that match come to you, with a free estimate of whether you qualify.')}</p>
        {can.edit && <Button variant="primary" icon={BellPlus} onClick={() => setDraft({})}>{tx('New alert')}</Button>}
      </div>
      <div className="stack">
        {unknown && <Notice tone="warn" action={<Button size="sm" onClick={close}>{tx('Close')}</Button>}>{tx('We couldn’t find this alert. It was deleted, or it belongs to another of your companies.')}</Notice>}
        {prefs?.email_problem && <Notice tone="warn">{tx(PROBLEM[prefs.email_problem] || PROBLEM.bounced, { email: prefs.email })}</Notice>}
        {off && items.length > 0 && <Notice tone="warn" action={<Button as={Link} size="sm" to="/settings#messages">{tx('Open Settings')}</Button>}>{tx('Tender alerts are switched off in Settings, so nothing is sent.')}</Notice>}

        {suggested.length > 0 && (
          <section className="panel" aria-labelledby="al-ideas">
            <div className="panel-head"><h2 id="al-ideas">{tx('Made for you')}</h2></div>
            <ul className="line-list">
              {suggested.map((i) => (
                <li key={i.name}>
                  <span className="grow"><span className="strong">{i.name}</span>
                    <span className="block xsmall muted">{tx('From {what}', { what: i.because.map((b) => tx(BECAUSE[b] || b)).join(', ') })}</span></span>
                  <Button size="sm" onClick={() => setDraft({ name: i.name, filters: i.filters })}>{tx('Set this alert')}</Button>
                </li>
              ))}
            </ul>
          </section>
        )}

        {searches.isLoading ? <SkeletonList rows={3} /> : searches.isError ? <ErrorState error={searches.error} onRetry={searches.refetch} /> : items.length === 0 ? (
          <EmptyState icon={BellRing} title={tx('No alerts yet')} actions={can.edit && <Button variant="primary" onClick={() => setDraft({})}>{tx('Set your first alert')}</Button>}>
            {running === 0 ? tx('Alerts run once you have bought any credit pack.') : tx('Your first alert is free. We write only when something new matches.')}
          </EmptyState>
        ) : (
          <section className="panel" aria-labelledby="al-mine">
            <div className="panel-head"><h2 id="al-mine">{tx('Your alerts')}</h2></div>
            <ul className="line-list">{items.map((s, i) => <AlertRow key={s.id} s={s} waits={waits(s, i)} plan={plan} onEdit={can.edit ? () => setParams({ edit: s.id }, { replace: true }) : null} />)}</ul>
          </section>
        )}
        {plan && plan.kind !== 'free' && items.length > 0 && <PlanNote plan={plan} waiting={items.some(waits)} />}
        {running === 0 && items.length > 0 && <Notice action={<Button as={Link} size="sm" to="/billing">{tx('See packs')}</Button>}>{tx('Alerts run once you have bought any credit pack.')}</Notice>}
        {running === 1 && items.length > 0 && <Notice action={<Button as={Link} size="sm" to="/billing">{tx('See packs')}</Button>}>{plan?.used
          ? tx('The {n} tender searches of your pack are used. Your first alert goes on free, about once a week.', { n: plan.used })
          : tx('Your first alert runs free: every morning for two weeks, then about once a week. A credit pack gives tender searches for all your alerts.')}</Notice>}

        <Followed />
        <p className="small muted">{tx('Choose what else we send you, and where, in {settings}.', { settings: <Link to="/settings#messages">{tx('Settings')}</Link> })}</p>
      </div>
      {editing && can.edit && <AlertEditor key={editing.id || editing.name || 'new'} alert={editing} onClose={close} />}
    </div>
  );
}

/** What is left of a pack, or how many searches a pass runs a day. */
function PlanNote({ plan, waiting }) {
  if (plan.kind === 'pack') {
    return (
      <Notice tone={plan.searches <= 3 ? 'warn' : undefined} action={<Button as={Link} size="sm" to="/billing">{tx('See packs')}</Button>}>
        {tx('Your pack has {n} of {given} tender searches left, to use until {date}. An alert takes one search in each state every time it runs.', { n: plan.searches, given: plan.given, date: formatDate(plan.until) })}
      </Notice>
    );
  }
  return (
    <Notice tone={waiting ? 'warn' : undefined}>
      {tx('Your annual pass runs {n} searches a day until {date}. One alert in one state is one search, or two if it runs morning and afternoon.', { n: plan.searches, date: formatDate(plan.until) })}
      {waiting && <> {tx('Alerts marked “Not running” do not fit in it: delete one or use fewer states.')}</>}
    </Notice>
  );
}

function AlertRow({ s, waits, plan, onEdit }) {
  const del = useDeleteSearch();
  const { toast } = useToast();
  const [ask, setAsk] = useState(false);
  const find = new URLSearchParams(Object.entries(toFind(s.filters)));
  const often = FREQUENCIES.find(([k]) => k === (s.frequency || 'daily'))[1];
  return (
    <li>
      <div className="grow stack-sm">
        <span className="row"><span className="strong">{s.name}</span>
          {s.new_count > 0 && <Badge tone="info">{tx('{n} new', { n: s.new_count })}</Badge>}
          {waits && <Badge>{!plan || plan.kind === 'free' ? tx('Waiting for a credit pack') : tx('Not running')}</Badge>}</span>
        <span className="small muted">{describe(s.filters).join(' · ') || tx('All open tenders')}</span>
        <span className="xsmall faint row">
          <span>{tx(often)}</span>
          {s.email_digest && <span className="nowrap"><Mail aria-hidden="true" className="inline-icon" /> {tx('Email')}</span>}
          {s.whatsapp && <span className="nowrap"><MessageCircle aria-hidden="true" className="inline-icon" /> WhatsApp</span>}
          {!waits && <span>{s.last_match_at ? tx('Last match {when}', { when: formatRelative(s.last_match_at) }) : s.last_run_at ? tx('Nothing new yet') : tx('Not run yet')}</span>}
        </span>
      </div>
      <Button size="sm" as={Link} to={`/find?${find}`} icon={Search}>{tx('See tenders')}</Button>
      {onEdit && <IconButton label={tx('Change {name}', { name: s.name })} icon={Pencil} onClick={onEdit} />}
      {onEdit && <IconButton label={tx('Delete {name}', { name: s.name })} icon={Trash2} onClick={() => setAsk(true)} />}
      <Dialog open={ask} onClose={() => setAsk(false)} title={tx('Delete this alert?')} footer={(
        <>
          <Button variant="ghost" onClick={() => setAsk(false)}>{tx('Keep it')}</Button>
          <Button variant="danger" loading={del.isPending} onClick={() => del.mutate(s.id, { onSuccess: () => toast(tx('Deleted')), onError: (e) => toast(e.message, 'error') })}>{tx('Delete')}</Button>
        </>
      )}>
        <p>{tx('You will get no more new tenders for “{name}”. To get fewer, change its words or how often it runs.', { name: s.name })}</p>
      </Dialog>
    </li>
  );
}

function Followed() {
  const q = useWatches();
  const follow = useFollow();
  const can = useCan();
  const { toast } = useToast();
  if (!q.data?.length) return null;
  return (
    <section className="panel" aria-labelledby="al-follow">
      <div className="panel-head"><h2 id="al-follow">{tx('Tenders you follow')}</h2><span className="small muted">{txCount(q.data.length, 'tender')}</span></div>
      <ul className="line-list">
        {q.data.map((w) => (
          <li key={w.irn}>
            <span className="grow"><Link className="strong" to={`/find/${encodeURIComponent(w.irn)}`}>{w.title}</Link>
              <span className="block xsmall muted">{[w.buyer, w.value_inr && formatINRShort(w.value_inr), w.emd_inr && `EMD ${formatINRShort(w.emd_inr)}`].filter(Boolean).join(' · ')}</span></span>
            <Countdown at={w.closing_at} />
            {can.edit && <Button size="sm" variant="ghost" disabled={follow.isPending} onClick={() => follow.mutate({ irn: w.irn, on: false }, { onError: (e) => toast(e.message, 'error') })}>{tx('Stop following')}</Button>}
          </li>
        ))}
      </ul>
    </section>
  );
}
