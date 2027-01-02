import { useState } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Button, Dialog, Field, Notice, useToast } from '../../ui';
import { invalidateBilling, useCredits } from '../../data/hooks';
import { tx, txCredits } from '../../lib/i18n';
import api from '../../services/api';

/** Someone who signed up with a password gets the welcome credits once they confirm their email. */
export function WelcomeCredits() {
  const credits = useCredits();
  const [sentTo, setSentTo] = useState(null);
  const waiting = credits.data?.welcomeWaiting;
  const send = useMutation({ mutationFn: () => api.sendConfirmCode(), onSuccess: (r) => setSentTo(r.email) });
  if (!waiting) return null;
  return (
    <>
      <Notice action={<Button size="sm" loading={send.isPending} onClick={() => send.mutate()}>{tx('Send code')}</Button>}>
        <strong>{tx('{credits} free credits are waiting for you.', { credits: waiting })}</strong> {tx('Confirm your email with a 6-digit code to add them.')}
        {send.isError && <span className="field-error" role="alert"> {send.error.message}</span>}
      </Notice>
      {sentTo && <ConfirmDialog email={sentTo} onClose={() => setSentTo(null)} />}
    </>
  );
}

export function ConfirmDialog({ email, onClose, onConfirmed }) {
  const [code, setCode] = useState('');
  const qc = useQueryClient();
  const { toast } = useToast();
  const confirm = useMutation({
    mutationFn: () => api.confirmEmail(code),
    onSuccess: (r) => {
      invalidateBilling(qc);
      toast(r.credits_added ? tx('Email confirmed. {credits} added.', { credits: txCredits(r.credits_added) }) : tx('Email confirmed.'));
      onConfirmed?.();
      onClose();
    },
  });
  const submit = (e) => {
    e?.preventDefault();
    if (code.length === 6 && !confirm.isPending) confirm.mutate();
  };
  return (
    <Dialog open onClose={onClose} title={tx('Confirm your email')} description={tx('We sent a 6-digit code to {email}.', { email })}
      footer={<>
        <Button variant="ghost" onClick={onClose}>{tx('Cancel')}</Button>
        <Button variant="primary" disabled={code.length !== 6} loading={confirm.isPending} onClick={submit}>{tx('Confirm email')}</Button>
      </>}>
      <form className="stack" onSubmit={submit}>
        <Field label={tx('Code')}>
          {(p) => <input className="input" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code}
            onChange={(e) => { setCode(e.target.value.replace(/\D/g, '').slice(0, 6)); confirm.reset(); }} {...p} />}
        </Field>
        {confirm.isError && <Notice tone="fail">{confirm.error.message}</Notice>}
      </form>
    </Dialog>
  );
}

/** A step that needs a confirmed email: says so, sends the code and carries on once it is confirmed. */
export function ConfirmFirst({ message, onConfirmed }) {
  const [sentTo, setSentTo] = useState(null);
  const send = useMutation({ mutationFn: () => api.sendConfirmCode(), onSuccess: (r) => setSentTo(r.email) });
  return (
    <>
      <Notice tone="warn" action={<Button size="sm" loading={send.isPending} onClick={() => send.mutate()}>{tx('Send code')}</Button>}>
        {message}
        {send.isError && <span className="field-error" role="alert"> {send.error.message}</span>}
      </Notice>
      {sentTo && <ConfirmDialog email={sentTo} onConfirmed={onConfirmed} onClose={() => setSentTo(null)} />}
    </>
  );
}
