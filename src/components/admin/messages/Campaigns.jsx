import { useState } from 'react';
import { Send } from 'lucide-react';
import { Badge, Button, Dialog, EmptyState, ErrorState, Field, Notice, SkeletonList, useToast } from '../../../ui';
import { STATES } from '../../../lib/alerts';
import { titleCaseSlug } from '../../../lib/format';
import { pct, useAdminChange, useAdminMessages, when } from './data';

const PAGES = [['', 'No button'], ['/find', 'Find tenders'], ['/alerts', 'Tender alerts'], ['/tenders', 'My tenders'], ['/company/documents', 'Company papers'], ['/billing', 'Billing']];
const EMPTY = { channel: 'email', subject: '', body: '', segment: 'all_users', state: '', work: '', cta_label: '', cta_path: '', holdout_pct: 0, at: '' };
const STATUS = { scheduled: ['Scheduled', 'time'], sending: ['Sending', 'navy'], sent: ['Sent', 'pass'], partial: ['Partly sent', 'warn'], stopped: ['Stopped', 'fail'], cancelled: ['Cancelled', undefined] };

export function Campaigns() {
  const [v, setV] = useState(EMPTY);
  // One key per draft: pressing Send again after a failure resumes the same campaign instead of writing to people twice.
  const [draftKey, setDraftKey] = useState(() => crypto.randomUUID());
  const [ask, setAsk] = useState(false);
  const change = useAdminChange();
  const { toast } = useToast();
  const set = (k) => (e) => { setV({ ...v, [k]: e.target.type === 'number' ? Number(e.target.value) : e.target.value }); setDraftKey(crypto.randomUUID()); };
  const query = new URLSearchParams(Object.entries({ segment: v.segment, channel: v.channel, state: v.state, work: v.work }).filter(([, x]) => x));
  const reach = useAdminMessages(`audience?${query}`);
  const a = reach.data;
  const wa = v.channel === 'whatsapp';
  const ready = v.subject.trim().length >= 3 && v.body.trim().length >= 5 && Boolean(v.cta_path) === Boolean(v.cta_label.trim());

  const draft = () => ({
    channel: v.channel, subject: v.subject.trim(), body: v.body.trim(), segment: v.segment, holdout_pct: v.holdout_pct, idempotency_key: draftKey,
    state: v.state || null, work: v.work || null, cta_label: v.cta_label.trim() || null, cta_path: v.cta_path || null,
    scheduled_at: v.at ? `${v.at}:00+05:30` : null, // the time is typed in India time
  });
  const send = () => change.mutate({ path: 'campaigns', body: draft() }, {
    onSuccess: () => { toast(v.at ? 'Scheduled' : 'Sending has started'); setAsk(false); setV(EMPTY); setDraftKey(crypto.randomUUID()); },
    onError: (e) => { toast(e.message, 'error'); setAsk(false); },
  });
  const test = () => change.mutate({ path: 'campaigns/test', body: draft() }, {
    onSuccess: (r) => toast(r.success ? `Test sent to ${r.recipient}` : `Not sent: ${r.status}`, r.success ? 'success' : 'error'),
    onError: (e) => toast(e.message, 'error'),
  });
  const select = (k, label, options, hint) => (
    <Field label={label} hint={hint}>{(p) => <select className="select" value={v[k]} onChange={set(k)} {...p}>{options.map(([x, l]) => <option key={x} value={x}>{l}</option>)}</select>}</Field>
  );

  return (
    <div className="stack">
      <section className="panel">
        <div className="panel-head"><h2>New campaign</h2></div>
        <div className="panel-body stack">
          <div className="alert-grid">
            {select('channel', 'Send by', [['email', 'Email'], ['whatsapp', 'WhatsApp']])}
            {select('segment', 'To', Object.entries(a?.segments || { all_users: 'Everyone who said yes to tips' }))}
            {select('state', 'In', [['', 'Any state'], ...STATES.map((s) => [s, titleCaseSlug(s)])])}
            {select('work', 'Who do', [['', 'Any work'], ...Object.entries(a?.works || {})])}
          </div>
          {reach.isError ? <Notice tone="fail">{reach.error.message}</Notice> : a && (
            <Notice tone={a.count && !a.paused ? 'info' : 'warn'}>
              <strong>{a.count} {a.count === 1 ? 'person' : 'people'}</strong> said yes and match.
              {a.no_room_now > 0 && ` ${a.no_room_now} already had their messages for this week; we wait up to 3 days for them.`}
              {wa && a.count > 0 && ` About ₹${a.cost_inr} in WhatsApp charges.`}
              {a.paused ? ' Tips and offers are paused, so nothing would go out.' : !a.in_hours && ' It is outside your sending hours now, so it starts when they open.'}
            </Notice>
          )}
          <Field label={wa ? 'Name of the campaign' : 'Subject'} hint={wa ? 'Only you see this.' : 'Say what is in it for them. Short subjects show fully on a phone.'}>
            {(p) => <input className="input" maxLength={wa ? 255 : 150} value={v.subject} onChange={set('subject')} placeholder="12 new road tenders in Nashik this week" {...p} />}
          </Field>
          <Field label="Message" hint={wa ? 'Goes into the approved “offer_update” template. 600 letters at most, no line breaks.' : 'Leave an empty line between paragraphs. The unsubscribe link is added for you.'}>
            {(p) => <textarea className="textarea" rows={6} maxLength={wa ? 600 : 12000} value={v.body} onChange={set('body')} {...p} />}
          </Field>
          <div className="alert-grid">
            {select('cta_path', 'Button opens', PAGES)}
            {v.cta_path && <Field label="Words on the button">{(p) => <input className="input" maxLength={60} value={v.cta_label} onChange={set('cta_label')} placeholder="See the tenders" {...p} />}</Field>}
            <Field label="When" hint="India time. Empty: now.">{(p) => <input type="datetime-local" className="input" value={v.at} onChange={set('at')} {...p} />}</Field>
            <Field label="Keep back, %" hint="This share gets nothing, so you can compare who bought.">{(p) => <input type="number" min={0} max={50} className="input" value={v.holdout_pct} onChange={set('holdout_pct')} {...p} />}</Field>
          </div>
          <div className="row">
            <Button variant="primary" icon={Send} disabled={!ready || !a?.count} onClick={() => setAsk(true)}>{v.at ? 'Schedule' : 'Send'}</Button>
            <Button disabled={!ready} loading={change.isPending && !ask} onClick={test}>Send me a test</Button>
          </div>
        </div>
      </section>
      <Dialog open={ask} onClose={() => setAsk(false)} title={v.at ? 'Schedule this campaign?' : 'Send this campaign?'}
        footer={<><Button variant="ghost" onClick={() => setAsk(false)}>Not yet</Button><Button variant="primary" loading={change.isPending} onClick={send}>{v.at ? 'Schedule' : 'Send'} to {a?.count}</Button></>}>
        <p>“{v.subject.trim()}” goes to {a?.count} {a?.count === 1 ? 'person' : 'people'} by {wa ? 'WhatsApp' : 'email'}{v.at ? ` on ${when(`${v.at}:00+05:30`)}` : ''}.{wa && ` It costs about ₹${a?.cost_inr}.`} You can stop it from the list below; messages already sent cannot be taken back.</p>
      </Dialog>
      <Sent change={change} />
    </div>
  );
}

function Sent({ change }) {
  const q = useAdminMessages('campaigns', {
    // Follow a campaign that is on its way, not one scheduled for next week.
    refetchInterval: ({ state }) => (state.data?.some((c) => c.status === 'sending' || (c.status === 'scheduled' && new Date(c.scheduled_at) <= new Date())) ? 4000 : false),
  });
  const { toast } = useToast();
  if (q.isLoading) return <SkeletonList rows={2} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={q.refetch} />;
  if (!q.data.length) return <EmptyState icon={Send} title="No campaigns yet" />;
  const act = (c, what) => change.mutate({ path: `campaigns/${c.id}/${what}` }, { onSuccess: () => toast(what === 'cancel' ? 'Stopped' : 'Going on'), onError: (e) => toast(e.message, 'error') });
  return (
    <section className="panel">
      <div className="panel-head"><h2>Campaigns</h2></div>
      <div className="table-wrap">
        <table className="table">
          <thead><tr><th scope="col">Campaign</th><th scope="col">Status</th><th scope="col" className="num">Sent</th><th scope="col" className="num">Opened</th><th scope="col" className="num">Clicked</th><th scope="col">Bought in 7 days</th><th scope="col"><span className="visually-hidden">Actions</span></th></tr></thead>
          <tbody>
            {q.data.map((c) => {
              const [label, tone] = STATUS[c.status] || [c.status];
              const r = c.results || {};
              const kept = r.members?.held_out || 0;
              return (
                <tr key={c.id}>
                  <td className="admin-msg"><span className="strong">{c.subject}</span><span className="block xsmall muted">{c.channel === 'whatsapp' ? 'WhatsApp' : 'Email'} · {c.segment_name}{c.audience.state && ` · ${titleCaseSlug(c.audience.state)}`} · {when(c.scheduled_at || c.created_at)}</span></td>
                  <td><Badge tone={tone}>{label}</Badge></td>
                  <td className="num">{c.sent_count} of {c.total_recipients}{c.failed_count > 0 && <span className="block xsmall text-fail">{c.failed_count} failed</span>}
                    {r.members?.late > 0 && <span className="block xsmall text-fail">{r.members.late} had no room in 3 days</span>}
                    {r.members?.unknown > 0 && <span className="block xsmall faint">{r.members.unknown} not known: the server stopped while sending</span>}</td>
                  <td className="num">{pct(r.opened, c.sent_count)}</td>
                  <td className="num">{r.clicked === null ? '–' : pct(r.clicked, c.sent_count)}</td>
                  <td className="small">{r.bought || 0} ({pct(r.bought, c.sent_count)}){kept > 0 && <span className="block xsmall faint">{r.bought_held_out} of {kept} kept back ({pct(r.bought_held_out, kept)})</span>}</td>
                  <td>{['scheduled', 'sending'].includes(c.status) && <Button size="sm" variant="ghost" onClick={() => act(c, 'cancel')}>Stop</Button>}
                    {['stopped', 'partial'].includes(c.status) && c.scheduled_at && <Button size="sm" onClick={() => act(c, 'continue')}>Go on</Button>}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}
