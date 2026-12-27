import { useState } from 'react';
import { PauseCircle, Pencil, PlayCircle } from 'lucide-react';
import { Button, Dialog, ErrorState, Field, Notice, SkeletonList, useToast } from '../../../ui';
import { pct, useAdminChange, useAdminMessages } from './data';

const GROUPS = [
  ['service', 'About their tenders', 'On until the person switches them off in Settings.'],
  ['marketing', 'Tips and offers', 'Only to people who said yes, inside the hours and the weekly limit below. The first that fits is sent, one a day. New ones start switched off: read them, send yourself a test, then tick them.'],
  ['account', 'Account', 'Always sent.'],
];
const GOAL = { tender: 'added a tender', paper: 'added a paper', alert: 'set an alert', use: 'used credits or a free read', pay: 'paid' };

export function Automatic() {
  const q = useAdminMessages('messages');
  const change = useAdminChange();
  const { toast } = useToast();
  const [editing, setEditing] = useState(null);
  if (q.isLoading) return <SkeletonList rows={6} />;
  if (q.isError) return <ErrorState error={q.error} onRetry={q.refetch} />;
  const { messages, control } = q.data;
  const save = (path, body, done = 'Saved') => change.mutate({ path, method: 'PATCH', body }, {
    onSuccess: () => toast(done), onError: (e) => toast(e.message, 'error'),
  });

  return (
    <div className="stack">
      <Notice
        tone={control.marketing_paused ? 'warn' : 'info'}
        action={(
          <Button size="sm" icon={control.marketing_paused ? PlayCircle : PauseCircle} loading={change.isPending}
            onClick={() => save('control', { marketing_paused: !control.marketing_paused }, control.marketing_paused ? 'Tips and offers are on' : 'Tips and offers are paused')}>
            {control.marketing_paused ? 'Start again' : 'Pause tips and offers'}
          </Button>
        )}
      >
        {control.marketing_paused ? 'Tips, offers and campaigns are paused. Alerts, reminders and account mail still go out.'
          : 'Everything is running. The pause button stops tips, offers and campaigns at once, never alerts or reminders.'}
      </Notice>

      {GROUPS.map(([purpose, title, hint]) => (
        <section className="panel" key={purpose}>
          <div className="panel-head"><div className="stack-sm"><h2>{title}</h2><p className="small muted">{hint}</p></div></div>
          <div className="table-wrap">
            <table className="table">
              <thead><tr>
                <th scope="col">Message</th><th scope="col">Email</th><th scope="col">WhatsApp</th>
                <th scope="col" className="num">Sent, 30 days</th><th scope="col" className="num">Opened</th><th scope="col" className="num">Clicked</th><th scope="col">Within 3 days</th><th scope="col"><span className="visually-hidden">Edit</span></th>
              </tr></thead>
              <tbody>
                {messages.filter((m) => m.purpose === purpose).map((m) => (
                  <Row key={m.key} m={m} busy={change.isPending} onEdit={() => setEditing(m)}
                    onSwitch={(channel, on) => save(`messages/${m.key}`, { [channel]: on }, `${m.name}: ${channel === 'email' ? 'email' : 'WhatsApp'} ${on ? 'on' : 'off'}`)} />
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ))}
      <p className="small muted">
        Opens are counted by a small picture in the email, which some mail programs load by themselves. Trust clicks and the last column more.
        WhatsApp counts are added to the same columns; “read” counts as opened.
      </p>
      <Limits key={JSON.stringify(control)} control={control} onSave={save} busy={change.isPending} />
      {editing && <WordsDialog m={editing} onClose={() => setEditing(null)} />}
    </div>
  );
}

function Row({ m, busy, onSwitch, onEdit }) {
  const mail = m.results?.email || {};
  const wa = m.results?.whatsapp || {};
  const add = (k) => (mail[k] || 0) + (wa[k] || 0);
  const sent = add('sent');
  const always = m.purpose === 'account';
  const t = m.whatsapp_template;
  return (
    <tr>
      <td className="admin-msg"><span className="strong">{m.name}</span>{m.edited && <span className="xsmall faint"> · your words</span>}<span className="block xsmall muted">{m.when}</span></td>
      <td>{always ? 'Always' : <input type="checkbox" className="tick" checked={m.email} disabled={busy} aria-label={`${m.name}: email`} onChange={(e) => onSwitch('email', e.target.checked)} />}</td>
      <td>{!t ? <span className="faint">–</span> : always ? 'Always' : (
        <label className="nowrap"><input type="checkbox" className="tick" checked={m.whatsapp} disabled={busy} aria-label={`${m.name}: WhatsApp`} onChange={(e) => onSwitch('whatsapp', e.target.checked)} />
          <span className="block xsmall faint">₹{t.price_inr} each</span></label>)}</td>
      <td className="num">{sent}{wa.simulated > 0 && <span className="block xsmall faint">{wa.simulated} on trial</span>}</td>
      <td className="num">{pct(add('opened'), sent)}</td>
      <td className="num">{pct(mail.clicked || 0, mail.sent)}</td>
      <td className="small">{m.goal && mail.sent ? <>{pct(mail.acted || 0, mail.sent)} {GOAL[m.goal]}
        {mail.held_out > 0 && <span className="block xsmall faint">{pct(mail.acted_held_out || 0, mail.held_out)} of the {mail.held_out} kept back</span>}</> : <span className="faint">–</span>}</td>
      <td>{m.text && <Button size="sm" variant="ghost" icon={Pencil} aria-label={`Edit ${m.name}`} onClick={onEdit}>Edit</Button>}</td>
    </tr>
  );
}

function WordsDialog({ m, onClose }) {
  const [text, setText] = useState(m.text);
  const [shown, setShown] = useState(null);
  const change = useAdminChange();
  const { toast } = useToast();
  const set = (k) => (e) => { setText((o) => ({ ...o, [k]: e.target.value })); setShown(null); };
  const words = { subject: text.subject, heading: text.heading, body: text.body, button: text.button };
  const run = (path, body, method, ok) => change.mutate({ path: `messages/${m.key}${path}`, method, body }, { onSuccess: ok, onError: (e) => toast(e.message, 'error') });
  return (
    <Dialog open wide onClose={onClose} title={m.name} description={m.when}
      footer={(
        <>
          {m.edited && <Button variant="ghost" onClick={() => run('', { reset_text: true }, 'PATCH', () => { toast('Back to our words'); onClose(); })}>Use our words</Button>}
          <Button variant="ghost" onClick={() => run('/preview', { text: words }, 'POST', setShown)}>Preview</Button>
          <Button variant="ghost" onClick={() => run('/test', { text: words }, 'POST', (r) => toast(r.success ? `Test sent to ${r.recipient}` : `Not sent: ${r.status}`, r.success ? 'success' : 'error'))}>Send me a test</Button>
          <Button variant="primary" loading={change.isPending} onClick={() => run('', { text: words }, 'PATCH', () => { toast('Saved'); onClose(); })}>Save</Button>
        </>
      )}>
      <div className="stack">
        {m.variables.length > 0 && <p className="small muted">You can use {m.variables.map((v) => `{${v}}`).join(', ')}. We put in the right value for each person.</p>}
        <Field label="Subject">{(p) => <input className="input" maxLength={150} value={text.subject} onChange={set('subject')} {...p} />}</Field>
        <Field label="Heading">{(p) => <input className="input" maxLength={150} value={text.heading} onChange={set('heading')} {...p} />}</Field>
        <Field label="Text" hint="Each line is a paragraph.">{(p) => <textarea className="textarea" rows={6} maxLength={3000} value={text.body} onChange={set('body')} {...p} />}</Field>
        <Field label="Button" hint={`Opens ${m.text.path}`}>{(p) => <input className="input" maxLength={40} value={text.button} onChange={set('button')} {...p} />}</Field>
        {shown && <div className="stack-sm"><p className="small strong">{shown.subject}</p><iframe title="Preview" sandbox="" srcDoc={shown.html} className="mail-frame" /></div>}
      </div>
    </Dialog>
  );
}

const TIMES = [['digest_hour', 'Morning alerts'], ['second_digest_hour', 'Afternoon alerts'], ['reminder_hour', 'Reminders'], ['weekly_hour', 'Monday summary'], ['lifecycle_hour', 'Daily tips']];

function Limits({ control, onSave, busy }) {
  const [v, setV] = useState(control);
  const set = (k) => (e) => setV({ ...v, [k]: e.target.type === 'number' ? Number(e.target.value) : e.target.value });
  const changed = Object.fromEntries(Object.entries(v).filter(([k, x]) => x !== control[k]));
  const time = (k, label) => <Field key={k} label={label}>{(p) => <input type="time" className="input" value={v[k]} onChange={set(k)} {...p} />}</Field>;
  const number = (k, label, hint, max) => <Field label={label} hint={hint}>{(p) => <input type="number" min={0} max={max} className="input" value={v[k]} onChange={set(k)} {...p} />}</Field>;
  return (
    <section className="panel">
      <div className="panel-head"><div className="stack-sm"><h2>Hours and limits</h2><p className="small muted">India time.</p></div></div>
      <form className="panel-body stack" onSubmit={(e) => { e.preventDefault(); onSave('control', changed); }}>
        <div className="alert-grid">{TIMES.map(([k, l]) => time(k, l))}</div>
        <div className="alert-grid">
          {time('marketing_from', 'Tips and offers from')}
          {time('marketing_to', 'Tips and offers until')}
          {number('marketing_per_week', 'Tips and offers a week, per person', 'Campaigns count too.', 7)}
          {number('holdout_pct', 'Keep back, %', 'This share gets no tips, so you can see what the tips really change. Use 10 once you have a few hundred people.', 50)}
          {number('free_alert_calls', 'Alert searches a day for free companies', `At most ₹${(v.free_alert_calls * 0.5).toFixed(2)} a day. 0 stops free alerts.`, 500)}
          {number('whatsapp_monthly_inr', 'WhatsApp budget a month, ₹', 'Sending stops when it is reached. Sign-in codes go on.', 1000000)}
          <Field label="Your WhatsApp Business number" hint="People connect by writing to it.">{(p) => <input className="input" value={v.whatsapp_number} onChange={set('whatsapp_number')} placeholder="+919876543210" {...p} />}</Field>
        </div>
        <div className="row"><Button type="submit" variant="primary" loading={busy} disabled={!Object.keys(changed).length}>Save hours and limits</Button></div>
      </form>
    </section>
  );
}
