import { useState } from 'react';
import { ArrowRightLeft } from 'lucide-react';
import { Button, Dialog, Field, Notice, useToast } from '../../ui';
import { useTransferCredits, useWorkspaces } from '../../data/platform';
import { tx, txCredits } from '../../lib/i18n';

/** For someone who owns more than one company: move bought credits out of the current one. */
export function MoveCredits() {
  const owned = (useWorkspaces().data || []).filter((c) => c.role === 'owner');
  const from = owned.find((c) => c.is_current);
  const [open, setOpen] = useState(false);
  if (!from || owned.length < 2) return null;
  return (
    <>
      <Button icon={ArrowRightLeft} onClick={() => setOpen(true)}>{tx('Move credits')}</Button>
      {open && <MoveDialog from={from} others={owned.filter((c) => !c.is_current)} onClose={() => setOpen(false)} />}
    </>
  );
}

function MoveDialog({ from, others, onClose }) {
  const [to, setTo] = useState(others[0].tenant_id);
  const [amount, setAmount] = useState('');
  const [key, setKey] = useState(() => crypto.randomUUID());
  const move = useTransferCredits();
  const { toast } = useToast();
  const n = /^\d+$/.test(amount.trim()) ? Number(amount) : 0;
  // Another amount or company is another transfer; a retry of the same one must not move credits twice.
  const change = (set) => (e) => { set(e.target.value); setKey(crypto.randomUUID()); move.reset(); };
  const submit = (e) => {
    e?.preventDefault();
    if (!n) return;
    move.mutate({ from_tenant_id: from.tenant_id, to_tenant_id: to, credits: n, idempotency_key: key }, {
      onSuccess: () => { toast(tx('{credits} moved', { credits: txCredits(n) })); onClose(); },
    });
  };
  return (
    <Dialog open onClose={onClose} title={tx('Move credits out of {company}', { company: from.name })}
      description={tx('Bought credits move with their expiry date. Free welcome credits stay where they are.')}
      footer={<>
        <Button variant="ghost" onClick={onClose}>{tx('Cancel')}</Button>
        <Button variant="primary" disabled={!n} loading={move.isPending} onClick={submit}>{n ? tx('Move {credits}', { credits: txCredits(n) }) : tx('Move credits')}</Button>
      </>}>
      <form className="stack" onSubmit={submit}>
        <Field label={tx('To')}>
          {(p) => <select className="select" value={to} onChange={change(setTo)} {...p}>{others.map((c) => <option key={c.tenant_id} value={c.tenant_id}>{c.name}</option>)}</select>}
        </Field>
        <Field label={tx('Credits')}>
          {(p) => <input className="input" inputMode="numeric" value={amount} onChange={change(setAmount)} {...p} />}
        </Field>
        {move.isError && <Notice tone="fail">{move.error.message}</Notice>}
      </form>
    </Dialog>
  );
}
