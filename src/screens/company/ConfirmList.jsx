import { useState } from 'react';
import { Check, ClipboardCheck, Pencil } from 'lucide-react';
import { Button, Field, Notice, useToast } from '../../ui';
import { useConfirmFact, useConfirmFacts, usePendingFacts, useRejectFact } from '../../data/verdict';
import { parseINR, pluralize } from '../../lib/format';
import { factSummary, missingText, readyToConfirm } from '../../lib/verdict';
import { amountError, amountText, currentFyEnd, fyLabel } from './shared';
import { MoneyField } from './MoneyField';

const TEXT = { name: 'Name', client: 'Client or department', number: 'Number', issuer: 'Issued by' };
const DATE = { completion_date: 'Date completed', valid_until: 'Valid till', issued_on: 'Date of issue' };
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
    return fact.required.includes(k) && !form[k].trim() ? 'Fill this in.' : undefined;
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
          <option value="">Choose</option>
          {options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </select>
      )}
    </Field>
  );
  return (
    <form className="stack" onSubmit={submit} noValidate>
      <div className="co-grid">
        {keys.map((k) => {
          if (k === 'value_inr') return <MoneyField key={k} label="Amount" value={form[k]} onChange={set(k)} error={errorOf(k)} />;
          if (k === 'year') return select(k, 'Financial year', years.map((y) => [String(y), fyLabel(y)]));
          if (k === 'msme_category') return select(k, 'Category on the certificate', ['Micro', 'Small', 'Medium'].map((v) => [v, v]));
          if (k === 'activity') return select(k, 'Main activity', [['manufacturing', 'Manufacturing'], ['services', 'Services'], ['trading', 'Trading']]);
          return (
            <Field key={k} label={(k === 'number' && !['gstin', 'pan', 'udyam'].includes(fact.key) && fact.label) || TEXT[k] || DATE[k]} error={errorOf(k)}>
              {(p) => <input className="input" type={DATE[k] ? 'date' : 'text'} value={form[k]} onChange={(e) => set(k)(e.target.value)} {...p} />}
            </Field>
          );
        })}
      </div>
      <div className="row">
        <Button type="submit" size="sm" variant="primary" loading={saving}>Save and confirm</Button>
        <Button size="sm" variant="ghost" onClick={onCancel}>Cancel</Button>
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
  const save = (fields) => confirm.mutate({ id: fact.id, fields }, { onSuccess: () => toast('Confirmed') });
  const error = confirm.error || reject.error;

  return (
    <li className="co-confirm stack-sm">
      <div className="co-docrow-head">
        <div className="grow stack-sm">
          <span className="small"><span className="strong">{fact.type === 'turnover' && fact.fields.year ? 'Turnover' : fact.label}</span>{factSummary(fact) && `: ${factSummary(fact)}`}</span>
          <span className="xsmall faint co-file-name">
            {fact.filename ? `From ${fact.filename}` : 'Read from a file you uploaded'}
            {fact.replaces && `. Replaces ${fact.replaces}`}
          </span>
          {fact.quote && <q className="xsmall muted co-quote">{fact.quote}</q>}
          {!ready && <span className="xsmall text-warn">Not found in the file: {missingText(fact.missing)}. Please add it.</span>}
        </div>
        {!editing && (
          <div className="row co-docrow-side">
            {ready && <Button size="sm" variant="secondary" icon={Check} loading={confirm.isPending} onClick={() => save({})}>Correct</Button>}
            <Button size="sm" variant={ready ? 'secondary' : 'primary'} icon={Pencil} onClick={() => setEditing(true)}>{ready ? 'Edit' : 'Fill in'}</Button>
            <Button size="sm" variant="ghost" loading={reject.isPending} onClick={() => reject.mutate(fact.id, { onSuccess: () => toast('Removed') })}>Not ours</Button>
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
  const confirmAll = () => all.mutate(sure.map((f) => f.id), { onSuccess: (r) => toast(`${pluralize(r.confirmed, 'detail')} confirmed`) });
  if (pending.isError) {
    return <Notice tone="warn" action={<Button size="sm" onClick={() => pending.refetch()}>Try again</Button>}>We couldn’t load the details waiting for you to confirm.</Notice>;
  }
  if (!list.length) return null;
  return (
    <section className="panel" aria-labelledby="co-confirm">
      <div className="panel-head">
        <div>
          <h2 id="co-confirm" className="row"><ClipboardCheck aria-hidden="true" className="co-file-icon" />Confirm these <span className="muted small">({list.length})</span></h2>
          <p className="xsmall muted">We read these from your papers. They count in eligibility checks only after you say they are correct.</p>
        </div>
        {sure.length > 1 && (
          <Button size="sm" variant="primary" icon={Check} loading={all.isPending} onClick={confirmAll}>
            {sure.length === list.length ? `All ${sure.length} are correct` : `The ${sure.length} complete ones are correct`}
          </Button>
        )}
      </div>
      {all.isError && <div className="panel-body"><Notice tone="fail">{all.error.message}</Notice></div>}
      <ul className="ledger co-doclist">{list.map((f) => <Row key={f.id} fact={f} />)}</ul>
    </section>
  );
}
