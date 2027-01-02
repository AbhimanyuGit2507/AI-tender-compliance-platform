import { useMemo, useState } from 'react';
import { Button, Field, Notice, Term, useToast } from '../../ui';
import { useUpdateVault } from '../../data/hooks';
import { msg, tx } from '../../lib/i18n';
import { ForEditors } from '../shared/ForEditors';
import { MSME_ACTIVITY, MSME_CATEGORY } from './labels';
import { GSTIN_RE, PAN_RE, UDYAM_RE, gstinAddsUp, useServerForm, useUnsavedWarning } from './shared';

const BUSINESS_TYPES = [
  msg('Proprietorship'),
  msg('Partnership firm'),
  'LLP',
  msg('Private limited company'),
  msg('Public limited company'),
  msg('Cooperative society'),
  msg('Other'),
];

function toForm(v) {
  return {
    company_name: v.company_name || '',
    business_type: v.business_type || '',
    gstin: v.gstin || '',
    pan: v.pan || '',
    is_msme: v.is_msme ? 'yes' : 'no',
    msme_reg_no: v.msme_reg_no || '',
    msme_category: v.msme_category || '',
    msme_activity: v.msme_activity || '',
    is_startup: v.is_startup ? 'yes' : 'no',
    startup_reg_no: v.startup_reg_no || '',
    location: v.location || '',
    signatory_name: v.signatory_name || '',
    signatory_designation: v.signatory_designation || '',
    office_phone: v.office_phone || '',
    office_email: v.office_email || '',
  };
}

function validate(f) {
  const e = {};
  if (!f.company_name.trim()) e.company_name = tx('Enter your company name.');
  if (f.gstin && !GSTIN_RE.test(f.gstin)) e.gstin = tx('GSTIN has 15 characters, like 27ABCDE1234F1Z0. Check the number on your GST certificate.');
  else if (f.gstin && !gstinAddsUp(f.gstin)) e.gstin = tx('One character of this GSTIN is wrong. Compare it with your GST certificate.');
  if (f.pan && !PAN_RE.test(f.pan)) e.pan = tx('PAN has 10 characters, like ABCDE1234F.');
  if (!e.gstin && !e.pan && f.gstin && f.pan && f.gstin.slice(2, 12) !== f.pan) {
    e.pan = tx('This PAN doesn’t match the one inside your GSTIN ({pan}).', { pan: f.gstin.slice(2, 12) });
  }
  if (f.is_msme === 'yes') {
    if (!f.msme_reg_no) e.msme_reg_no = tx('Enter your Udyam number, or choose No.');
    else if (!UDYAM_RE.test(f.msme_reg_no)) e.msme_reg_no = tx('Udyam numbers look like UDYAM-MH-12-0012345.');
  }
  if (f.is_startup === 'yes' && !f.startup_reg_no.trim()) e.startup_reg_no = tx('Enter your DPIIT certificate number, or choose No.');
  if (f.office_phone && !/^\+?[0-9][0-9 -]{7,14}$/.test(f.office_phone.trim())) e.office_phone = tx('Enter a phone number with 8 to 15 digits.');
  if (f.office_email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(f.office_email.trim())) e.office_email = tx('Enter an email like office@yourfirm.in.');
  return e;
}

function toPayload(f) {
  const msme = f.is_msme === 'yes';
  const startup = f.is_startup === 'yes';
  return {
    company_name: f.company_name.trim(),
    business_type: f.business_type,
    gstin: f.gstin,
    pan: f.pan,
    is_msme: msme,
    msme_reg_no: msme ? f.msme_reg_no : null,
    msme_category: msme ? f.msme_category || null : null,
    msme_activity: msme ? f.msme_activity || null : null,
    is_startup: startup,
    startup_reg_no: startup ? f.startup_reg_no.trim() : null,
    location: f.location.trim(),
    signatory_name: f.signatory_name.trim(),
    signatory_designation: f.signatory_designation.trim(),
    office_phone: f.office_phone.trim(),
    office_email: f.office_email.trim(),
  };
}

function YesNo({ legend, name, value, onChange }) {
  return (
    <fieldset className="co-yesno">
      <legend className="field-label">{legend}</legend>
      <div className="row">
        {['yes', 'no'].map((opt) => (
          <label key={opt} className="chip-toggle">
            <input type="radio" name={name} value={opt} checked={value === opt} onChange={() => onChange(opt)} />
            {opt === 'yes' ? tx('Yes') : tx('No')}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

export default function Details({ vault }) {
  const server = useMemo(() => toForm(vault), [vault]);
  const { form, setForm, dirty, reset } = useServerForm(server);
  const [touched, setTouched] = useState({});
  const [tried, setTried] = useState(false);
  const [saveError, setSaveError] = useState(null);
  const save = useUpdateVault();
  const { toast } = useToast();
  useUnsavedWarning(dirty);

  const errors = validate(form);
  const show = (k) => ((tried || touched[k]) ? errors[k] : undefined);
  const set = (k, upper) => (e) => {
    const v = upper ? e.target.value.toUpperCase().replace(/\s/g, '') : e.target.value;
    setForm((f) => ({ ...f, [k]: v }));
  };
  // Characters 3 to 12 of a GSTIN are its owner's PAN.
  const setGstin = (e) => {
    const gstin = e.target.value.toUpperCase().replace(/\s/g, '');
    setForm((f) => ({ ...f, gstin, pan: !f.pan && GSTIN_RE.test(gstin) ? gstin.slice(2, 12) : f.pan }));
  };
  const blur = (k) => () => setTouched((t) => ({ ...t, [k]: true }));
  const types = form.business_type && !BUSINESS_TYPES.includes(form.business_type)
    ? [form.business_type, ...BUSINESS_TYPES]
    : BUSINESS_TYPES;

  const onSubmit = async (e) => {
    e.preventDefault();
    setTried(true);
    setSaveError(null);
    if (Object.keys(errors).length) return;
    try {
      await save.mutateAsync(toPayload(form));
      setTried(false);
      setTouched({});
      toast(tx('Saved'));
    } catch (err) {
      setSaveError(err?.message || tx('The server didn’t respond.'));
    }
  };

  const text = (k, label, extra = {}) => (
    <Field label={label} error={show(k)} hint={extra.hint}>
      {(p) => (
        <input
          className="input"
          value={form[k]}
          onChange={extra.onChange || set(k, extra.upper)}
          onBlur={blur(k)}
          autoComplete={extra.autoComplete || 'off'}
          type={extra.type || 'text'}
          inputMode={extra.inputMode}
          maxLength={extra.maxLength}
          placeholder={extra.placeholder}
          spellCheck={extra.upper ? false : undefined}
          {...p}
        />
      )}
    </Field>
  );

  return (
    <form className="stack" onSubmit={onSubmit} noValidate><ForEditors>
      <div className="panel">
        <div className="panel-head"><h2>{tx('Registration')}</h2></div>
        <div className="panel-body co-grid">
          {text('company_name', tx('Company name'), { autoComplete: 'organization' })}
          <Field label={tx('Business type')}>
            {(p) => (
              <select className="select" value={form.business_type} onChange={set('business_type')} {...p}>
                <option value="">{tx('Choose…')}</option>
                {types.map((t) => <option key={t} value={t}>{tx(t)}</option>)}
              </select>
            )}
          </Field>
          {text('gstin', 'GSTIN', { upper: true, onChange: setGstin, maxLength: 15, placeholder: '27ABCDE1234F1Z0', hint: tx('15 characters, from your GST certificate. We fill in the PAN from it.') })}
          {text('pan', 'PAN', { upper: true, maxLength: 10, placeholder: 'ABCDE1234F', hint: tx('Company PAN, or the proprietor’s PAN.') })}
        </div>
      </div>

      <div className="panel">
        <div className="panel-head"><h2>{tx('MSE and startup status')}</h2></div>
        <div className="panel-body stack">
          <p className="small muted">
            {tx('Registered {mses} are often exempt from paying the {emd} and tender fee.', { mses: <Term k="mse">{tx('MSEs')}</Term>, emd: <Term k="emd">{tx('EMD')}</Term> })}
          </p>
          <div className="co-grid">
            <YesNo legend={tx('Registered as MSE (Udyam)?')} name="is_msme" value={form.is_msme} onChange={(v) => setForm((f) => ({ ...f, is_msme: v }))} />
            {form.is_msme === 'yes'
              ? text('msme_reg_no', tx('Udyam number'), { upper: true, maxLength: 19, placeholder: 'UDYAM-MH-12-0012345' })
              : <span aria-hidden="true" />}
            {form.is_msme === 'yes' && (
              <>
                <Field label={tx('Category on the certificate')} hint={tx('Medium enterprises usually do not get the EMD exemption.')}>
                  {(p) => (
                    <select className="select" value={form.msme_category} onChange={set('msme_category')} {...p}>
                      <option value="">{tx('Choose')}</option>
                      {MSME_CATEGORY.map((c) => <option key={c} value={c}>{tx(c)}</option>)}
                    </select>
                  )}
                </Field>
                <Field label={tx('Main activity on the certificate')} hint={tx('Traders usually do not get the exemption.')}>
                  {(p) => (
                    <select className="select" value={form.msme_activity} onChange={set('msme_activity')} {...p}>
                      <option value="">{tx('Choose')}</option>
                      {MSME_ACTIVITY.map(([v, l]) => <option key={v} value={v}>{tx(l)}</option>)}
                    </select>
                  )}
                </Field>
              </>
            )}
            <YesNo legend={tx('Recognised startup (DPIIT)?')} name="is_startup" value={form.is_startup} onChange={(v) => setForm((f) => ({ ...f, is_startup: v }))} />
            {form.is_startup === 'yes'
              ? text('startup_reg_no', tx('DPIIT certificate number'), { upper: true, placeholder: 'DIPP12345' })
              : <span aria-hidden="true" />}
          </div>
        </div>
      </div>

      <div className="panel">
        <div className="panel-head"><h2>{tx('Address and contact')}</h2></div>
        <div className="panel-body co-grid">
          <Field label={tx('Registered address')} className="co-span">
            {(p) => (
              <textarea className="textarea" value={form.location} onChange={set('location')} autoComplete="street-address" rows={3} {...p} />
            )}
          </Field>
          {text('signatory_name', tx('Authorised signatory'), { autoComplete: 'name', hint: tx('The person who signs bids, usually with the {dsc}.', { dsc: <Term k="dsc">DSC</Term> }) })}
          {text('signatory_designation', tx('Signatory’s designation'), { placeholder: tx('e.g. Proprietor, Director') })}
          {text('office_phone', tx('Office phone'), { type: 'tel', inputMode: 'tel', autoComplete: 'tel' })}
          {text('office_email', tx('Office email'), { type: 'email', inputMode: 'email', autoComplete: 'email' })}
        </div>
      </div>

      {saveError && (
        <Notice tone="fail">{tx('Your details weren’t saved: {reason} Your changes are still here. Try again.', { reason: saveError })}</Notice>
      )}
      {tried && Object.keys(errors).length > 0 && (
        <Notice tone="fail">{tx('Fix the highlighted fields, then save.')}</Notice>
      )}

      <div className="co-savebar row">
        <Button type="submit" variant="primary" disabled={!dirty} loading={save.isPending}>{tx('Save details')}</Button>
        {dirty && <Button variant="ghost" onClick={() => { reset(); setTried(false); setTouched({}); }}>{tx('Discard changes')}</Button>}
        <span className="small faint">{dirty ? tx('You have unsaved changes.') : tx('All changes saved.')}</span>
      </div>
    </ForEditors></form>
  );
}
