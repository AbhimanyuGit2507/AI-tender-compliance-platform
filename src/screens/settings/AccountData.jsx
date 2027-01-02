import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useMutation, useQuery } from '@tanstack/react-query';
import { Download } from 'lucide-react';
import { Button, Dialog, ErrorState, Field, Notice, SkeletonList, useToast } from '../../ui';
import { useAuth } from '../../context/AuthContext';
import { formatDate } from '../../lib/format';
import { tx, txCount, txCredits } from '../../lib/i18n';
import api from '../../services/api';

/** The person's own data as a file, and the end of their account. */
export function AccountData() {
  const [closing, setClosing] = useState(false);
  const { toast } = useToast();
  const save = useMutation({
    mutationFn: () => api.downloadMyData(),
    onSuccess: () => toast(tx('Your data is downloaded.')),
    onError: (e) => toast(e.status === 429 ? e.message : tx('The download stopped. Check your connection and try again.'), 'error'),
  });
  return (
    <section className="panel" aria-labelledby="st-data">
      <div className="panel-head"><h2 id="st-data">{tx('Your data and account')}</h2></div>
      <div className="panel-body row-between">
        <p className="small muted grow">{tx('One zip with your papers, tender files, results you paid for, EMD records and payments. It can take a few minutes.')}</p>
        <Button icon={Download} loading={save.isPending} onClick={() => save.mutate()}>{tx('Download my data')}</Button>
      </div>
      <div className="panel-body row-between">
        <p className="small muted grow">{tx('Deletes your account, the companies you own and everything in them. This cannot be undone.')}</p>
        <Button variant="danger" onClick={() => setClosing(true)}>{tx('Delete my account')}</Button>
      </div>
      {closing && <CloseDialog onClose={() => setClosing(false)} />}
    </section>
  );
}

function CloseDialog({ onClose }) {
  const about = useQuery({ queryKey: ['account-closing'], queryFn: () => api.accountClosing(), gcTime: 0, staleTime: 0 });
  const [byCode, setByCode] = useState(false);
  const [secret, setSecret] = useState('');
  const [sure, setSure] = useState(false);
  const { toast } = useToast();
  const { logout } = useAuth();
  const navigate = useNavigate();
  const data = about.data;
  const withCode = byCode || (data && !data.has_password);

  const send = useMutation({ mutationFn: () => api.sendCloseCode() });
  const close = useMutation({
    mutationFn: () => api.closeAccount(withCode ? { otp: secret } : { password: secret }),
    onSuccess: () => {
      toast(tx('Your account is deleted.'));
      logout();
      navigate('/login');
    },
  });
  const ready = sure && (withCode ? secret.length === 6 : secret.length > 0);
  const submit = (e) => {
    e.preventDefault();
    if (ready && !close.isPending) close.mutate();
  };
  const switchToCode = () => { setByCode(true); setSecret(''); close.reset(); };

  let body;
  if (about.isLoading) body = <SkeletonList rows={2} h={48} />;
  else if (about.isError) body = <ErrorState title={tx('This didn’t load.')} error={about.error} onRetry={about.refetch} />;
  else if (data.blocked) body = <Notice tone="warn">{data.blocked.message}</Notice>;
  else {
    body = (
      <form id="close-account" className="stack" onSubmit={submit}>
        {data.companies.map((c, i) => <Loss key={i} company={c} />)}
        {data.other_companies > 0 && <p className="small">{tx('You also leave the other companies you work in. Their data stays with them.')}</p>}
        <p className="small muted">{tx('We keep only payment records and invoices, as tax law requires. Save your data and invoices first if you need them.')}</p>
        <label className="check">
          <input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} />
          <span>{tx('I understand that this cannot be undone.')}</span>
        </label>
        {withCode ? (
          <>
            <Notice action={<Button size="sm" loading={send.isPending} onClick={() => send.mutate()}>{send.isSuccess ? tx('Send again') : tx('Send code')}</Button>}>
              {send.isSuccess ? tx('We sent a 6-digit code to {email}.', { email: data.email }) : tx('We send a 6-digit code to {email} to make sure it is you.', { email: data.email })}
              {send.isError && <span className="field-error" role="alert"> {send.error.message}</span>}
            </Notice>
            {send.isSuccess && (
              <Field label={tx('Code')}>
                {(p) => <input className="input" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={secret}
                  onChange={(e) => { setSecret(e.target.value.replace(/\D/g, '').slice(0, 6)); close.reset(); }} {...p} />}
              </Field>
            )}
          </>
        ) : (
          <>
            <Field label={tx('Your password')}>
              {(p) => <input className="input" type="password" autoComplete="current-password" value={secret}
                onChange={(e) => { setSecret(e.target.value); close.reset(); }} {...p} />}
            </Field>
            <div className="row"><Button size="sm" variant="ghost" onClick={switchToCode}>{tx('Use a code by email instead')}</Button></div>
          </>
        )}
        {close.isError && <Notice tone="fail">{close.error.message}</Notice>}
      </form>
    );
  }
  return (
    <Dialog open onClose={onClose} busy={close.isPending} title={tx('Delete your account?')}
      footer={<>
        <Button variant="ghost" disabled={close.isPending} onClick={onClose}>{tx('Keep my account')}</Button>
        {data && !data.blocked && <Button variant="danger" type="submit" form="close-account" disabled={!ready} loading={close.isPending}>{tx('Delete everything')}</Button>}
      </>}>
      {body}
    </Dialog>
  );
}

/** What goes with one company. */
function Loss({ company: c }) {
  return (
    <div className="stack-sm">
      <p className="strong">{c.name}</p>
      <ul className="small">
        <li>{tx('{tenders} and {papers} are deleted', { tenders: txCount(c.tenders, 'tender'), papers: txCount(c.papers, 'paper') })}</li>
        {c.credits > 0 && <li className="text-warn">{tx('{credits} unused, lost without a refund', { credits: txCredits(c.credits) })}</li>}
        {c.pass_until && <li className="text-warn">{tx('Annual pass until {date}, lost without a refund', { date: formatDate(c.pass_until) })}</li>}
        {c.other_people > 0 && <li className="text-warn">{tx('Other people who lose this company: {n}', { n: c.other_people })}</li>}
      </ul>
    </div>
  );
}
