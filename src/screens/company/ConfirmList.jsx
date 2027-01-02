import { useState } from 'react';
import { Check, ClipboardCheck, Pencil } from 'lucide-react';
import { Button, Field, Notice, useToast } from '../../ui';
import { useConfirmFact, useConfirmFacts, usePendingFacts, useRejectFact } from '../../data/verdict';
import { parseINR } from '../../lib/format';
import { msg, tx, txCount } from '../../lib/i18n';
import { factSummary, missingText, readyToConfirm } from '../../lib/verdict';
import { amountError, amountText, currentFyEnd, fyLabel } from './shared';
import { MSME_ACTIVITY, MSME_CATEGORY } from './labels';
import { MoneyField } from './MoneyField';

const TEXT = { name: msg('Name'), client: msg('Client or department'), number: msg('Number'), issuer: msg('Issued by') };
const DATE = { completion_date: msg('Date completed'), valid_until: msg('Valid till'), issued_on: msg('Date of issue') };
const SHOWN = {
  turnover: ['year', 'value_inr'],
  work: ['name', 'client', 'value_inr', 'completion_date'],
  certificate: ['name', 'valid_until'],
  amount: ['value_inr', 'issued_on'],
  registration: ['number', 'msme_category', 'activity'],
};

function EditForm({ fact, onSave, onCancel, saving }) {
  const keys = SHOWN[fact.type].filter((k) => k in fact.fields);
  const [form, setForm] = useState(() => Object.fromEntries(keys.map((k) => [k, k === 'value_inr' ? amountText(fact.fields[k]) : String(fact.fields[k] ?? '')])));
  const [tried, setTried] = useState(false);
  const set = (k) => (v) => setForm((f) => ({ ...f, [k]: v }));
  const errorOf = (k) => {
    if (!tried) return undefined;
    if (k === 'value_inr') return amountError(form[k], { required: true, positive: true }) || undefined;
    return fact.required.includes(k) && !form[k].trim() ? tx('Fill this in.') : undefined;
  };
  const submit = (e) => {
    e.preventDefault();
    setTried(true);
    const bad = keys.some((k) => (k === 'value_inr' ? amountError(form[k], { required: true, positive: true }) : fact.required.includes(k) && !form[k].trim()));
    if (bad) return;
    onSave(Object.fromEntries(keys.map((k) => [k, k === 'value_inr' ? parseINR(form[k]) : k === 'year' ? Number(form[k]) : form[k].trim() || null])));
  };
  const years = Array.from({ length: 13 }, (_, i) => currentFyEnd() - i);
  const select = (k, label, options) => (
    <Field key={k} label={label} error={errorOf(k)}>
      {(p) => (
        <select className="select" value={form[k]} onChange={(e) => set(k)(e.target.value)} {...p}>
          <option value="">{tx('Choose')}</option>
          {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      )}
    </Field>
  );
  return (
    <form className="stack" onSubmit={submit} noValidate>
      <div className="co-grid">
        {keys.map((k) => {
          if (k === 'value_inr') return <MoneyField key={k} label={tx('Amount')} value={form[k]} onChange={set(k)} error={errorOf(k)} />;
          if (k === 'year') return select(k, tx('Financial year'), years.map((y) => [String(y), fyLabel(y)]));
          if (k === 'msme_category') return select(k, tx('Category on the certificate'), MSME_CATEGORY.map((v) => [v, tx(v)]));
          if (k === 'activity') return select(k, tx('Main activity'), MSME_ACTIVITY.map(([v, l]) => [v, tx(l)]));
          return (
            <Field key={k} label={tx((k === 'number' && !['gstin', 'pan', 'udyam'].includes(fact.key) && fact.label) || TEXT[k] || DATE[k])} error={errorOf(k)}>
              {(p) => <input className="input" type={DATE[k] ? 'date' : 'text'} value={form[k]} onChange={(e) => set(k)(e.target.value)} {...p} />}
            </Field>
          );
        })}
      </div>
      <div className="row">
        <Button type="submit" size="sm" variant="primary" loading={saving}>{tx('Save and confirm')}</Button>
        <Button size="sm" variant="ghost" onClick={onCancel}>{tx('Cancel')}</Button>
      </div>
    </form>
  );
}

function Row({ fact }) {
  const [editing, setEditing] = useState(false);
  const confirm = useConfirmFact();
  const reject = useRejectFact();
  const { toast } = useToast();
  const ready = readyToConfirm(fact);
  const save = (fields) => confirm.mutate({ id: fact.id, fields }, { onSuccess: () => toast(tx('Confirmed')) });
  const error = confirm.error || reject.error;

  return (
    <li className="co-confirm stack-sm">
      <div className="co-docrow-head">
        <div className="grow stack-sm">
          <span className="small"><span className="strong">{fact.type === 'turnover' && fact.fields.year ? tx('Turnover') : tx(fact.label)}</span>{factSummary(fact) && `: ${factSummary(fact)}`}</span>
          <span className="xsmall faint co-file-name">
            {fact.filename ? tx('From {what}', { what: fact.filename }) : tx('Read from a file you uploaded')}
            {fact.replaces && `. ${tx('Replaces {old}', { old: fact.replaces })}`}
          </span>
          {fact.quote && <q className="xsmall muted co-quote">{fact.quote}</q>}
          {!ready && <span className="xsmall text-warn">{tx('Not found in the file: {list}. Please add it.', { list: fact.missing.map((k) => tx(missingText([k]))).join(', ') })}</span>}
        </div>
        {!editing && (
          <div className="row co-docrow-side">
            {ready && <Button size="sm" variant="secondary" icon={Check} loading={confirm.isPending} onClick={() => save({})}>{tx('Correct')}</Button>}
            <Button size="sm" variant={ready ? 'secondary' : 'primary'} icon={Pencil} onClick={() => setEditing(true)}>{ready ? tx('Edit') : tx('Fill in')}</Button>
            <Button size="sm" variant="ghost" loading={reject.isPending} onClick={() => reject.mutate(fact.id, { onSuccess: () => toast(tx('Removed')) })}>{tx('Not ours')}</Button>
          </div>
        )}
      </div>
      {editing && <EditForm fact={fact} saving={confirm.isPending} onSave={save} onCancel={() => setEditing(false)} />}
      {error && <Notice tone="fail">{error.message}</Notice>}
    </li>
  );
}

/** Details read from papers. None of them count in an eligibility check until the user says yes. */
export function ConfirmList() {
  const pending = usePendingFacts();
  const all = useConfirmFacts();
  const { toast } = useToast();
  const list = Array.isArray(pending.data) ? pending.data : [];
  // `sure`: complete, replaces nothing saved, and no other paper says something else.
  const sure = list.filter((f) => f.sure);
  const confirmAll = () => all.mutate(sure.map((f) => f.id), { onSuccess: (r) => toast(tx('{count} confirmed', { count: txCount(r.confirmed, 'detail') })) });
  if (pending.isError) {
    return <Notice tone="warn" action={<Button size="sm" onClick={() => pending.refetch()}>{tx('Try again')}</Button>}>{tx('We couldn’t load the details waiting for you to confirm.')}</Notice>;
  }
  if (!list.length) return null;
  return (
    <section className="panel" aria-labelledby="co-confirm">
      <div className="panel-head">
        <div>
          <h2 id="co-confirm" className="row"><ClipboardCheck aria-hidden="true" className="co-file-icon" />{tx('Confirm these')} <span className="muted small">({list.length})</span></h2>
          <p className="xsmall muted">{tx('We read these from your papers. They count in eligibility checks only after you say they are correct.')}</p>
        </div>
        {sure.length > 1 && (
          <Button size="sm" variant="primary" icon={Check} loading={all.isPending} onClick={confirmAll}>
            {sure.length === list.length ? tx('All {n} are correct', { n: sure.length }) : tx('The {n} complete ones are correct', { n: sure.length })}
          </Button>
        )}
      </div>
      {all.isError && <div className="panel-body"><Notice tone="fail">{all.error.message}</Notice></div>}
      <ul className="ledger co-doclist">{list.map((f) => <Row key={f.id} fact={f} />)}</ul>
    </section>
  );
}
