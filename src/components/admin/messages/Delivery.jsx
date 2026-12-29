import { useEffect, useState } from 'react';
import { Check, X } from 'lucide-react';
import { Badge, Button, ErrorState, SkeletonList, useToast } from '../../../ui';
import api from '../../../services/api';
import { pct, useAdminChange, useAdminMessages, when } from './data';

function Step({ ok, title, children }) {
  return (
    <li>
      <Badge tone={ok ? 'pass' : 'warn'} icon={ok ? Check : X}>{ok ? 'Ready' : 'To do'}</Badge>
      <div className="grow"><span className="strong">{title}</span><div className="small muted">{children}</div></div>
    </li>
  );
}

function Copy({ text }) {
  const { toast } = useToast();
  return <button type="button" className="link-btn small" onClick={() => navigator.clipboard.writeText(text).then(() => toast('Copied'), () => toast('Select the address and copy it', 'error'))}>Copy</button>;
}

export function Delivery() {
  const q = useAdminMessages('health');
  const stopped = useAdminMessages('suppressions');
  const change = useAdminChange();
  const { toast } = useToast();
  if (q.isLoading) return <SkeletonList rows={5} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={q.refetch} />;
  const { email, site, people, searches } = q.data;
  return (
    <div className="stack">
      <section className="panel panel-pad">
        <dl className="totals">
          {[['Accounts', people.all], ['Want tender alerts', people.tender_alerts], ['Said yes to tips', people.tips], ['Newsletter', people.newsletter], ['WhatsApp on', people.whatsapp], ['WhatsApp proved', people.whatsapp_verified], ...(searches ? [['Tender searches today', `${searches.today} of ${searches.cap}`]] : [])]
            .map(([l, n]) => <div key={l}><dt>{l}</dt><dd>{n}</dd></div>)}
        </dl>
      </section>
      <section className="panel">
        <div className="panel-head"><h2>Email set-up</h2></div>
        <ul className="line-list">
          <Step ok={email.connected} title="Brevo connected">{email.connected ? `Sends as ${email.sender}. Replies go to ${email.reply_to}.` : 'Set BREVO_API_KEY on the server.'}</Step>
          <Step ok={Boolean(site.ok)} title="Links open this site">{site.ok ? site.url : site.checked ? `${site.configured} does not open BidBharo yet, so links use ${site.used}. We look again every hour.` : `Not checked yet. Links use ${site.url}.`}</Step>
          <Step ok={Boolean(email.last_report_at)} title="Brevo tells us what arrived">
            {email.last_report_at ? `Last report ${when(email.last_report_at)}.` : 'In Brevo open Transactional, Settings, Webhooks. Add this address and tick delivered, opened, clicked, hard bounce, spam, blocked and unsubscribed:'}
            <span className="block break"><code>{email.webhook_url}</code> <Copy text={email.webhook_url} /></span>
          </Step>
          <Step ok={email.sent > 0 && email.delivered / email.sent > 0.9} title="Mail arrives">
            {email.sent} sent in 30 days, {pct(email.delivered, email.sent)} reported delivered, {email.bounced} came back, {email.complained} marked as spam, {email.failed} refused. {email.last_24h} in the last 24 hours. Brevo’s free plan sends 300 a day.
          </Step>
        </ul>
      </section>
      <section className="panel">
        <div className="panel-head"><div className="stack-sm"><h2>Addresses we no longer write to</h2><p className="small muted">They came back or were marked as spam. Writing to them again hurts delivery for everyone.</p></div></div>
        {!stopped.data?.length ? <p className="panel-body small muted">None.</p> : (
          <ul className="line-list">
            {stopped.data.map((s) => (
              <li key={s.email}><span className="grow">{s.email}<span className="block xsmall muted">{s.reason === 'complained' ? 'Marked as spam' : 'Came back'} · {when(s.created_at)}</span></span>
                {s.reason !== 'complained' && <Button size="sm" variant="ghost" onClick={() => change.mutate({ path: `suppressions/${encodeURIComponent(s.email)}`, method: 'DELETE' }, { onSuccess: () => toast('We will try again'), onError: (e) => toast(e.message, 'error') })}>Try again</Button>}</li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}

export function WhatsApp({ onOpenAutomatic }) {
  const q = useAdminMessages('health');
  const list = useAdminMessages('messages');
  const [log, setLog] = useState([]);
  useEffect(() => { api.getAdminCommsOverview().then((d) => setLog(d.whatsapp_logs || []), () => {}); }, []);
  if (q.isLoading || list.isLoading) return <SkeletonList rows={5} />;
  if (q.isError || list.isError) return <ErrorState error={q.error || list.error} onRetry={() => { q.refetch(); list.refetch(); }} />;
  const { whatsapp: wa, people } = q.data;
  const { control, messages } = list.data;
  const live = wa.mode === 'live';
  return (
    <div className="stack">
      <section className="panel">
        <div className="panel-head"><h2>WhatsApp set-up</h2><Badge tone={live ? 'pass' : 'warn'}>{live ? `Live by ${wa.provider}` : 'Trial: written to the log, not sent'}</Badge></div>
        <ul className="line-list">
          <Step ok={live} title="Business account connected">{live ? `Sending by ${wa.provider}.` : `Verify the business with Meta, use a number that is not active in the WhatsApp app, then set ${['WHATSAPP_PROVIDER', ...wa.missing_env].join(', ')} on the server. The account must pay in rupees by 31 December 2026.`}</Step>
          <Step ok={Boolean(control.whatsapp_number)} title="Number people write to">{control.whatsapp_number || <>Add it under <button type="button" className="link-btn" onClick={onOpenAutomatic}>Hours and limits</button>.</>}</Step>
          <Step ok={Boolean(wa.last_reply_at)} title="Replies reach us">{wa.last_reply_at ? `Last one ${when(wa.last_reply_at)}.` : 'Needed for STOP, START and delivery reports. Set this address as the webhook, with messages and user_preferences ticked:'}
            <span className="block break"><code>{wa.webhook_url}</code> <Copy text={wa.webhook_url} /></span></Step>
          <Step ok={people.whatsapp_verified > 0} title="People connected">{people.whatsapp_verified} proved their number, {people.whatsapp} ticked yes. Offers go only to proved numbers.</Step>
        </ul>
      </section>
      <section className="panel panel-pad"><dl className="totals"><div><dt>Spent this month</dt><dd>₹{wa.spent_inr}</dd></div><div><dt>Budget</dt><dd>₹{control.whatsapp_monthly_inr}</dd></div></dl>
        <p className="small muted">New tenders and offers stop at 80% of the budget. The rest is kept for deadlines.</p></section>
      <section className="panel">
        <div className="panel-head"><div className="stack-sm"><h2>Templates</h2><p className="small muted">Meta must approve each one, with this name, kind and text, before it can be sent.</p></div></div>
        <div className="table-wrap"><table className="table">
          <thead><tr><th scope="col">Template</th><th scope="col">Kind</th><th scope="col" className="num">Each, with GST</th><th scope="col">Text</th></tr></thead>
          <tbody>{messages.filter((m) => m.whatsapp_template).map(({ whatsapp_template: t, name }) => (
            <tr key={t.name}><td><code>{t.name}</code><span className="block xsmall muted">{name}</span></td><td>{t.category.toLowerCase()}</td><td className="num">₹{t.price_inr}</td><td className="small admin-msg">{t.text}</td></tr>))}</tbody>
        </table></div>
      </section>
      {log.length > 0 && (
        <section className="panel">
          <div className="panel-head"><h2>Last messages</h2></div>
          <div className="table-wrap"><table className="table"><tbody>{log.slice(0, 15).map((w) => (
            <tr key={w.id}><td>{w.recipient_phone}</td><td><code>{w.template_name}</code></td><td>{w.status}{w.error_message && <span className="block xsmall text-fail">{w.error_message}</span>}</td><td className="nowrap">{when(`${w.created_at}Z`)}</td></tr>))}</tbody></table></div>
        </section>
      )}
    </div>
  );
}
