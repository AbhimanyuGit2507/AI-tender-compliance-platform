import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Eye } from 'lucide-react';
import { Button, Dialog, Field, Notice, VerdictStamp, useToast } from '../../ui';
import { useAlertIdeas, useAlertPreview, useMessagePrefs, useSaveAlert } from '../../data/messages';
import { FREQUENCIES, STATES, TYPES, describe, toFilters, toForm } from '../../lib/alerts';
import { titleCaseSlug } from '../../lib/format';
import { tx, txCount } from '../../lib/i18n';

/** Set up or change one tender alert. `alert` may be a saved one, an idea, or the filters of the Find page. */
export function AlertEditor({ alert, onClose }) {
  const [v, setV] = useState(() => toForm(alert));
  const [bad, setBad] = useState(null);
  const save = useSaveAlert();
  const preview = useAlertPreview();
  const wa = useMessagePrefs().data?.whatsapp;
  const plan = useAlertIdeas().data?.plan;
  const { toast } = useToast();
  const set = (k) => (e) => {
    setV((o) => ({ ...o, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }));
    setBad(null);
    preview.reset();
  };

  const withFilters = (run) => {
    const { filters, error } = toFilters(v);
    if (error) return setBad(error);
    return run(filters);
  };
  const submit = () => withFilters((filters) => save.mutate(
    { id: alert?.id, name: (v.name.trim() || describe(filters).slice(0, 3).join(' · ') || tx('All open tenders')).slice(0, 80), filters,
      email_digest: v.email_digest, whatsapp: v.whatsapp, frequency: v.frequency },
    { onSuccess: () => { toast(alert?.id ? tx('Alert changed') : tx('Alert set')); onClose(); } },
  ));
  const amount = (k, label, hint) => (
    <Field label={label} hint={hint} error={bad === k ? tx('Write an amount like ₹50 L or ₹2 Cr.') : undefined}>
      {(p) => <input className="input" inputMode="text" value={v[k]} onChange={set(k)} placeholder="50 L" {...p} />}
    </Field>
  );
  const state = (k, label, none) => (
    <Field label={label}>
      {(p) => (
        <select className="select" value={v[k]} onChange={set(k)} {...p}>
          <option value="">{none}</option>
          {STATES.map((s) => <option key={s} value={s}>{titleCaseSlug(s)}</option>)}
        </select>
      )}
    </Field>
  );
  const nowhere = !v.email_digest && !v.whatsapp;

  return (
    <Dialog
      open wide onClose={onClose}
      title={alert?.id ? tx('Change this alert') : tx('New tender alert')}
      description={tx('We write only when something new matches.')}
      footer={(
        <>
          <Button variant="ghost" icon={Eye} loading={preview.isPending} busyLabel={tx('Looking…')} onClick={() => withFilters((f) => preview.mutate(f))}>{tx('Try it')}</Button>
          <Button variant="primary" loading={save.isPending} onClick={submit}>{alert?.id ? tx('Save changes') : tx('Set alert')}</Button>
        </>
      )}
    >
      <div className="stack">
        <Field label={tx('Your kind of work')} hint={tx('A few words with commas between. A tender with any of them matches.')}>
          {(p) => <input className="input" value={v.words} onChange={set('words')} maxLength={600} placeholder="road, cement concrete, culvert" {...p} />}
        </Field>
        <Field label={tx('Leave out tenders with these words')}>
          {(p) => <input className="input" value={v.not_words} onChange={set('not_words')} maxLength={600} placeholder="supply, auction, manpower" {...p} />}
        </Field>
        <div className="alert-grid">
          {state('state', tx('State'), tx('All states'))}
          {v.state && state('also', tx('Also in'), tx('No other state'))}
          {v.state && v.also && state('third', tx('And in'), tx('No other state'))}
          <Field label={tx('Type')}>
            {(p) => <select className="select" value={v.category} onChange={set('category')} {...p}>{TYPES.map(([k, l]) => <option key={k} value={k}>{tx(l)}</option>)}</select>}
          </Field>
          {amount('min', tx('Value from'))}
          {amount('max', tx('Value up to'))}
          {amount('emd_max', tx('EMD up to'))}
        </div>
        {v.not_states && <p className="small muted">{tx('Never from {states}.', { states: v.not_states.split(',').map((s) => titleCaseSlug(s.trim())).join(', ') })}{' '}
          <button type="button" className="link-btn" onClick={() => setV((o) => ({ ...o, not_states: '' }))}>{tx('Allow them again')}</button></p>}
        <label className="check"><input type="checkbox" checked={v.emd_free} onChange={set('emd_free')} /><span>{tx('Only tenders without EMD, or with an exemption')}</span></label>
        <label className="check"><input type="checkbox" checked={v.fit} onChange={set('fit')} /><span>{tx('Only ones I likely qualify for')}</span></label>

        <fieldset className="plain-set">
          <legend className="field-label">{tx('How often')}</legend>
          <div className="row">
            {FREQUENCIES.map(([k, l]) => (
              <label key={k} className="chip-toggle"><input type="radio" name="frequency" value={k} checked={v.frequency === k} onChange={set('frequency')} />{tx(l)}</label>
            ))}
          </div>
          {v.frequency !== 'weekly' && plan?.kind === 'pack' && <p className="small muted mt-3">{tx('Each run takes {n} of the {left} searches left in your pack. Once a week makes them last longer.', { n: 1 + (v.state ? [v.also, v.also && v.third].filter(Boolean).length : 0), left: plan.searches })}</p>}
          {v.frequency === 'twice' && plan && <p className="small muted mt-3">{plan.kind === 'pass' ? tx('Morning and afternoon count as two searches.') : tx('The afternoon run comes with the annual pass. Until then this alert runs in the morning.')}</p>}
        </fieldset>
        <fieldset className="plain-set">
          <legend className="field-label">{tx('Where')}</legend>
          <div className="row">
            <label className="chip-toggle"><input type="checkbox" checked={v.email_digest} onChange={set('email_digest')} />{tx('Email')}</label>
            {(wa?.available || v.whatsapp) && <label className="chip-toggle"><input type="checkbox" checked={v.whatsapp} onChange={set('whatsapp')} />WhatsApp</label>}
          </div>
          {v.whatsapp && wa && !(wa.on && wa.verified) && <p className="small muted mt-3">{tx('Connect your WhatsApp in {settings} first.', { settings: <Link to="/settings#messages">{tx('Settings')}</Link> })}</p>}
          {v.whatsapp && plan && <p className="small muted mt-3">{plan.kind === 'pass' ? tx('On WhatsApp: at most one message a day.')
            : plan.kind === 'pack' ? tx('On WhatsApp: at most {n} messages a week while your pack has searches left. Write NEW to us there to see the latest matches at any time.', { n: plan.whatsapp_a_week })
              : tx('On WhatsApp: write NEW to us there to see your latest matches. Messages without asking come with a credit pack.')}</p>}
          {nowhere && <p className="small muted mt-3">{tx('You will see new matches only here in the app.')}</p>}
        </fieldset>
        <Field label={tx('Name')}>
          {(p) => <input className="input" value={v.name} onChange={set('name')} maxLength={80} placeholder={tx('We name it for you')} {...p} />}
        </Field>
        {save.isError && <Notice tone="fail">{save.error.message}</Notice>}
        {preview.isError && <Notice tone="fail">{preview.error.message}</Notice>}
        {preview.data && <Preview r={preview.data} />}
      </div>
    </Dialog>
  );
}

function Preview({ r }) {
  const ref = useRef(null);
  useEffect(() => { ref.current?.scrollIntoView?.({ block: 'nearest', behavior: 'smooth' }); }, [r]);
  return <div ref={ref}><Found r={r} /></div>;
}

function Found({ r }) {
  if (!r.count) return <Notice>{tx('Nothing new matched in the last 7 days. Use fewer limits, or more words for the same work.')}</Notice>;
  return (
    <section className="stack-sm" aria-live="polite">
      <p className="small strong">{tx('{tenders} in the last 7 days', { tenders: r.count >= 50 ? tx('50 or more tenders') : txCount(r.count, 'tender') })}</p>
      {r.too_many && <Notice tone="warn">{tx('That is too many to read each day. Add words to leave out, a state or a value range.')}</Notice>}
      <ul className="manage-list">
        {r.items.map((t) => (
          <li key={t.irn}>
            <span className="grow"><Link className="small strong" to={`/find/${encodeURIComponent(t.irn)}`} target="_blank">{t.title}</Link>
              <span className="block xsmall muted">{[t.value, t.closing, t.state].filter(Boolean).join(' · ')}</span></span>
            {t.verdict !== 'NEEDS_PROFILE' && <VerdictStamp verdict={t.verdict} size="sm" />}
          </li>
        ))}
      </ul>
    </section>
  );
}
