import { useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { MessageCircle } from 'lucide-react';
import { Button, ErrorState, Field, Notice, SkeletonList, useToast } from '../../ui';
import { useMessagePrefs, useRefreshMessagePrefs, useUpdateMessagePrefs } from '../../data/messages';
import api from '../../services/api';
import { msg, tx, txCount } from '../../lib/i18n';

const STREAMS = [
  ['tender_alerts', msg('New tenders for my alerts'), msg('Only when something new matches.')],
  ['deadlines', msg('Deadlines, papers and guarantees'), msg('Tenders about to close, closing dates that change, pre-bid meetings, papers and guarantees expiring, EMD to ask back.')],
  ['updates', msg('Progress of my tenders'), msg('Tender read, corrigendum found, bid file ready, credits running low.')],
  ['weekly_summary', msg('Reports'), msg('Your week ahead on Mondays and your month in numbers on the 1st. For owners and admins.')],
  ['tips', msg('Tips and offers'), msg('How to use BidBharo better, new features, offers. A few a week at most.')],
  ['newsletter', msg('Newsletter'), msg('Now and then: procurement rules and portal changes.')],
];
const DAYS = [7, 3, 1, 0];

/** What we send, by kind and channel. Each tick is saved at once. */
export function MessageSettings() {
  const q = useMessagePrefs();
  const update = useUpdateMessagePrefs();
  const { toast } = useToast();
  const box = useRef(null);
  const { hash } = useLocation();
  const loaded = Boolean(q.data);
  useEffect(() => { if (hash === '#messages' && loaded) box.current?.scrollIntoView?.({ block: 'start' }); }, [hash, loaded]);

  const save = (patch) => update.mutate(patch, {
    onSuccess: () => toast(tx('Saved')),
    onError: (e) => toast(tx('Not saved: {reason}', { reason: e.message }), 'error'),
  });

  let body;
  if (q.isLoading) body = <SkeletonList rows={4} h={40} />;
  else if (q.isError) body = <ErrorState error={q.error} onRetry={q.refetch} />;
  else {
    const { streams, whatsapp, closing_days: days, email } = q.data;
    const showWa = whatsapp.available || whatsapp.on;
    body = (
      <>
        <p className="small muted">{tx('Emails go to {email}. Changes save as you tick. Sign-in codes and receipts always come.', { email })}</p>
        <div className="table-wrap">
          <table className="table message-table">
            <thead><tr><th scope="col">{tx('What')}</th><th scope="col">{tx('Email')}</th>{showWa && <th scope="col">WhatsApp</th>}</tr></thead>
            <tbody>
              {STREAMS.map(([k, label, hint]) => (
                <tr key={k}>
                  <th scope="row"><span className="strong">{tx(label)}</span><span className="block xsmall faint">{tx(hint)}</span></th>
                  <td><Tick on={streams[k].email} label={`${tx(label)}: ${tx('Email')}`} busy={update.isPending} onChange={(v) => save({ streams: { [k]: { email: v } } })} /></td>
                  {showWa && <td>{'whatsapp' in streams[k] && <Tick on={streams[k].whatsapp} label={`${tx(label)}: WhatsApp`} busy={update.isPending || !whatsapp.on} onChange={(v) => save({ streams: { [k]: { whatsapp: v } } })} />}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <fieldset className="plain-set">
          <legend className="field-label">{tx('Remind me before a tender closes')}</legend>
          <div className="row">
            {DAYS.map((d) => (
              <label key={d} className="chip-toggle">
                <input type="checkbox" checked={days.includes(d)} disabled={update.isPending} onChange={(e) => save({ closing_days: e.target.checked ? [...days, d] : days.filter((x) => x !== d) })} />
                {d ? txCount(d, 'day') : tx('Same day')}
              </label>
            ))}
          </div>
        </fieldset>
        <p className="small">{tx('Choose which tenders we look for in {alerts}.', { alerts: <Link to="/alerts">{tx('Tender alerts')}</Link> })}</p>
      </>
    );
  }
  return (
    <section className="panel" aria-labelledby="st-messages" id="messages" ref={box}>
      <div className="panel-head"><h2 id="st-messages">{tx('What we send you')}</h2></div>
      <div className="panel-body stack">{body}</div>
    </section>
  );
}

function Tick({ on, label, busy, onChange }) {
  return <input type="checkbox" className="tick" checked={on} disabled={busy} aria-label={label} onChange={(e) => onChange(e.target.checked)} />;
}

/** The number, the yes, and the proof that the number is theirs: a message sent from it. */
export function WhatsAppSettings() {
  const prefs = useMessagePrefs();
  const refresh = useRefreshMessagePrefs();
  const { toast } = useToast();
  const [form, setForm] = useState(null); // {phone, on, lang}
  const [loadError, setLoadError] = useState(null);
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState(null);
  const [opened, setOpened] = useState(false);
  const [link, setLink] = useState(null); // shown when the browser did not let us open WhatsApp

  useEffect(() => {
    let active = true;
    api.getChannelPrefs()
      .then((d) => { if (active) { setForm({ phone: d.whatsapp_phone || '', on: Boolean(d.whatsapp_opt_in), lang: d.preferred_language || 'en' }); setLoadError(null); } })
      .catch((e) => { if (active) setLoadError(e); });
    return () => { active = false; };
  }, [attempt]);
  // They come back from WhatsApp to this page: ask again whether the message arrived.
  useEffect(() => {
    if (!opened) return undefined;
    window.addEventListener('focus', refresh);
    return () => window.removeEventListener('focus', refresh);
  }, [opened]); // eslint-disable-line react-hooks/exhaustive-deps

  const wa = prefs.data?.whatsapp;
  const save = async (e) => {
    e.preventDefault();
    setBusy('save');
    setError(null);
    try {
      const d = await api.updateChannelPrefs({ whatsapp_phone: form.phone.trim() || null, whatsapp_opt_in: form.on, preferred_language: form.lang });
      setForm({ phone: d.whatsapp_phone || '', on: Boolean(d.whatsapp_opt_in), lang: d.preferred_language || 'en' });
      refresh();
      toast(tx('Saved'));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  };
  const connect = async () => {
    setBusy('link');
    setError(null);
    // Opened on the click itself: after waiting for the server the browser takes it for a pop-up and blocks it.
    const tab = window.open('', '_blank');
    if (tab) tab.opener = null;
    try {
      const { url } = await api.getWhatsAppLink();
      setOpened(true);
      if (tab) tab.location.href = url;
      else setLink(url);
    } catch (err) {
      tab?.close();
      setError(err.message);
    } finally {
      setBusy('');
    }
  };

  let body;
  if (loadError) body = <ErrorState error={loadError} onRetry={() => setAttempt((n) => n + 1)} />;
  else if (!form || prefs.isLoading) body = <SkeletonList rows={2} h={38} />;
  else {
    const set = (k) => (e) => setForm({ ...form, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value });
    body = (
      <form className="stack" onSubmit={save} noValidate>
        {!wa?.available && <Notice>{tx('WhatsApp messages are not switched on yet. Save your number and choice now; until then reminders come by email and in the app.')}</Notice>}
        {wa?.available && wa.on && wa.verified && <Notice tone="pass">{tx('Connected to {phone}. Write DUE to us there to see what closes next, or STOP to stop.', { phone: wa.phone })}</Notice>}
        {wa?.available && !wa.verified && wa.can_link && (
          <div className="stack-sm">
            <p className="small">{tx('Send us the ready message from your phone. It proves the number is yours, and nobody else can sign it up.')}</p>
            <div className="row">
              <Button variant="primary" icon={MessageCircle} loading={busy === 'link'} onClick={connect}>{tx('Connect WhatsApp')}</Button>
              {link && <a className="small" href={link} target="_blank" rel="noreferrer">{tx('Open WhatsApp')}</a>}
              {opened && <button type="button" className="link-btn small" onClick={refresh}>{tx('I sent it')}</button>}
            </div>
          </div>
        )}
        <Field label={tx('WhatsApp number')} hint={tx('With country code, for example +919876543210. Reply STOP at any time to stop.')}>
          {(p) => <input className="input" type="tel" value={form.phone} onChange={set('phone')} placeholder="+919876543210" maxLength={24} {...p} />}
        </Field>
        <label className="check"><input type="checkbox" checked={form.on} onChange={set('on')} /><span className="strong">{tx('Get messages from BidBharo on WhatsApp')}</span></label>
        <Field label={tx('Language of the messages')}>
          {(p) => (
            <select className="select" value={form.lang} onChange={set('lang')} {...p}>
              <option value="en">English</option><option value="hi">हिन्दी</option><option value="hinglish">Hinglish</option>
            </select>
          )}
        </Field>
        {error && <Notice tone="fail">{error}</Notice>}
        <div className="row"><Button type="submit" loading={busy === 'save'}>{tx('Save')}</Button></div>
      </form>
    );
  }
  return (
    <section className="panel" aria-labelledby="st-whatsapp">
      <div className="panel-head"><h2 id="st-whatsapp">WhatsApp</h2></div>
      <div className="panel-body stack">{body}</div>
    </section>
  );
}
