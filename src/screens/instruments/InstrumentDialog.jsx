import { useState } from 'react';
import { Button, Dialog, Field, Notice, useToast } from '../../ui';
import { useTenders } from '../../data/hooks';
import { INSTRUMENT_KINDS, INSTRUMENT_MODES, INSTRUMENT_STATUS, useCreateInstrument, useUpdateInstrument } from '../../data/phase2';
import { formatINR, parseINR } from '../../lib/format';

const NEEDS_BANK = ['dd', 'bg', 'fdr'];
const HAS_EXPIRY = ['bg', 'fdr', 'dd'];

/** Add or edit an EMD / guarantee record. `initial` = existing record; `tenderId` preselects a tender. */
export function InstrumentDialog({ open, onClose, initial, tenderId, defaultAmount }) {
  const editing = Boolean(initial?.id);
  const tenders = useTenders();
  const create = useCreateInstrument();
  const update = useUpdateInstrument();
  const { toast } = useToast();
  const [f, setF] = useState(() => ({
    kind: initial?.kind || 'emd',
    mode: initial?.mode || 'online',
    amount: initial?.amount_inr ? String(initial.amount_inr) : defaultAmount ? String(defaultAmount) : '',
    tender_id: initial?.tender_id || tenderId || '',
    reference_no: initial?.reference_no || '',
    bank: initial?.bank || '',
    issued_on: initial?.issued_on || '',
    expires_on: initial?.expires_on || '',
    refund_due_on: initial?.refund_due_on || '',
    status: initial?.status || 'active',
    notes: initial?.notes || '',
  }));
  const [error, setError] = useState('');
  const set = (k) => (e) => setF((s) => ({ ...s, [k]: e.target.value }));
  const amount = parseINR(f.amount);
  const exempt = f.mode === 'exempt';
  const saving = create.isPending || update.isPending;

  const submit = async () => {
    if (!exempt && !(amount > 0)) return setError('Enter the amount, for example 3.68 L or 368000.');
    if (f.issued_on && f.expires_on && f.expires_on < f.issued_on) return setError('The expiry date is before the issue date.');
    setError('');
    const body = {
      kind: f.kind,
      mode: f.mode,
      amount_inr: exempt ? amount || 0 : amount,
      tender_id: f.tender_id || null,
      reference_no: f.reference_no.trim() || null,
      bank: NEEDS_BANK.includes(f.mode) ? f.bank.trim() || null : null,
      issued_on: f.issued_on || null,
      expires_on: HAS_EXPIRY.includes(f.mode) ? f.expires_on || null : null,
      refund_due_on: f.refund_due_on || null,
      notes: f.notes.trim() || null,
      ...(editing ? { status: f.status } : {}),
    };
    try {
      if (editing) await update.mutateAsync({ id: initial.id, patch: body });
      else await create.mutateAsync(body);
      toast(editing ? 'Saved' : 'Added');
      onClose();
    } catch (e) {
      setError(e.message);
    }
  };

  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={editing ? 'Edit record' : 'Add EMD or guarantee'}
      description="Record what you deposited, so you know what is locked and when to ask for it back."
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={saving} onClick={submit}>{editing ? 'Save' : 'Add'}</Button>
        </>
      }
    >
      <div className="stack">
        <div className="form-grid">
          <Field label="What it is">
            {(p) => (
              <select className="select" value={f.kind} onChange={set('kind')} {...p}>
                {INSTRUMENT_KINDS.map((k) => <option key={k.id} value={k.id}>{k.long}</option>)}
              </select>
            )}
          </Field>
          <Field label="How you paid">
            {(p) => (
              <select className="select" value={f.mode} onChange={set('mode')} {...p}>
                {INSTRUMENT_MODES.map((m) => <option key={m.id} value={m.id}>{m.label}</option>)}
              </select>
            )}
          </Field>
          <Field label="Amount" hint={amount ? formatINR(amount) : exempt ? 'Optional when exempt' : 'e.g. 3.68 L'}>
            {(p) => <input className="input" inputMode="decimal" value={f.amount} onChange={set('amount')} {...p} />}
          </Field>
          <Field label="Tender" hint="Optional">
            {(p) => (
              <select className="select" value={f.tender_id} onChange={set('tender_id')} {...p}>
                <option value="">Not linked to a tender</option>
                {(tenders.data || []).map((t) => <option key={t.id} value={t.id}>{t.title.slice(0, 70)}</option>)}
              </select>
            )}
          </Field>
          <Field label={f.mode === 'online' ? 'Transaction ID' : 'Reference no.'} hint="Optional">
            {(p) => <input className="input" value={f.reference_no} onChange={set('reference_no')} {...p} />}
          </Field>
          {NEEDS_BANK.includes(f.mode) && (
            <Field label="Bank">
              {(p) => <input className="input" value={f.bank} onChange={set('bank')} {...p} />}
            </Field>
          )}
          <Field label="Issued on" hint="Optional">
            {(p) => <input className="input" type="date" value={f.issued_on} onChange={set('issued_on')} {...p} />}
          </Field>
          {HAS_EXPIRY.includes(f.mode) && (
            <Field label="Valid until" hint="We remind you 30 and 7 days before">
              {(p) => <input className="input" type="date" value={f.expires_on} onChange={set('expires_on')} {...p} />}
            </Field>
          )}
          <Field label="Should be back by" hint="Optional. If the tender states it, we fill it after a loss">
            {(p) => <input className="input" type="date" value={f.refund_due_on} onChange={set('refund_due_on')} {...p} />}
          </Field>
          {editing && (
            <Field label="Status">
              {(p) => (
                <select className="select" value={f.status} onChange={set('status')} {...p}>
                  {INSTRUMENT_STATUS.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
                </select>
              )}
            </Field>
          )}
        </div>
        <Field label="Notes" hint="Optional">
          {(p) => <textarea className="textarea" rows={2} value={f.notes} onChange={set('notes')} {...p} />}
        </Field>
        {error && <Notice tone="fail">{error}</Notice>}
      </div>
    </Dialog>
  );
}
