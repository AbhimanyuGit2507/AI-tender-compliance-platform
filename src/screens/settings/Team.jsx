import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Copy, UserPlus } from 'lucide-react';
import { Badge, Button, Dialog, ErrorState, Field, Notice, SkeletonList, useToast } from '../../ui';
import {
  ROLE, useChangeRole, useInvite, useLeaveCompany, useRemoveMember, useResendInvite, useRevokeInvite, useTeam,
} from '../../data/platform';
import { formatDate } from '../../lib/format';
import { tx } from '../../lib/i18n';
import api from '../../services/api';
import { ConfirmFirst } from '../billing/WelcomeCredits';
import { roleName, roleWhat } from './roles';
import '../screens.css';
import '../platform.css';

const GIVEN = ['admin', 'member', 'viewer'];

export function Team({ company }) {
  const team = useTeam();
  const [link, setLink] = useState(null); // the last invite made or sent again
  const [removing, setRemoving] = useState(null);
  const change = useChangeRole();
  const resend = useResendInvite();
  const revoke = useRevokeInvite();
  const { toast } = useToast();
  const failed = (e) => toast(e.message, 'error');

  let body;
  if (team.isLoading) body = <SkeletonList rows={2} h={48} />;
  else if (team.isError) body = <ErrorState title={tx('Your team didn’t load.')} error={team.error} onRetry={team.refetch} />;
  else {
    const { members, invites, can_manage: manages, your_role: role } = team.data;
    body = (
      <>
        <ul className="line-list">
          {members.map((m) => (
            <li key={m.user_id}>
              <span className="grow"><span className="strong">{m.name}</span>{m.is_you && ` ${tx('(you)')}`}<span className="block xsmall muted">{m.email}</span></span>
              {manages && m.role !== 'owner' && !m.is_you ? (
                <>
                  <select className="select" aria-label={tx('Role of {name}', { name: m.name })} value={m.role} disabled={change.isPending}
                    onChange={(e) => change.mutate({ id: m.user_id, role: e.target.value }, { onSuccess: () => toast(tx('Role changed')), onError: failed })}>
                    {GIVEN.map((r) => <option key={r} value={r}>{roleName(r)}</option>)}
                  </select>
                  <Button size="sm" variant="ghost" onClick={() => setRemoving(m)} aria-label={tx('Remove {name}', { name: m.name })}>{tx('Remove')}</Button>
                </>
              ) : <Badge>{roleName(m.role)}</Badge>}
            </li>
          ))}
          {invites.map((i) => (
            <li key={i.id}>
              <span className="grow"><span className="break">{i.email}</span>
                <span className={`block xsmall ${i.expired ? 'text-warn' : 'muted'}`}>
                  {tx('Invited as {role}', { role: roleName(i.role).toLowerCase() })} · {i.expired ? tx('invite expired') : tx('valid until {expires_on}', { expires_on: formatDate(i.expires_at) })}
                </span>
              </span>
              <Button size="sm" loading={resend.isPending && resend.variables === i.id} aria-label={tx('Send the invite to {email} again', { email: i.email })}
                onClick={() => resend.mutate(i.id, { onSuccess: setLink, onError: failed })}>{tx('Send again')}</Button>
              <Button size="sm" variant="ghost" aria-label={tx('Cancel the invite to {email}', { email: i.email })}
                onClick={() => revoke.mutate(i.id, { onSuccess: () => { setLink(null); toast(tx('Invite cancelled')); }, onError: failed })}>{tx('Cancel')}</Button>
            </li>
          ))}
        </ul>
        {link && <InviteSent invite={link} />}
        {manages && <InviteForm onSent={setLink} />}
        <details className="small">
          <summary>{tx('What each role can do')}</summary>
          <ul>{Object.keys(ROLE).map((r) => <li key={r}><span className="strong">{roleName(r)}:</span> {roleWhat(r)}</li>)}</ul>
        </details>
        {role !== 'owner' && <Leave company={company} />}
      </>
    );
  }
  return (
    <section className="panel" aria-labelledby="st-team">
      <div className="panel-head"><h2 id="st-team">{tx('People in {company}', { company: company || tx('your company') })}</h2></div>
      <div className="panel-body stack">{body}</div>
      {removing && <RemoveDialog member={removing} onClose={() => setRemoving(null)} />}
    </section>
  );
}

function InviteForm({ onSent }) {
  const invite = useInvite();
  const [email, setEmail] = useState('');
  const [role, setRole] = useState('member');
  const submit = (e) => {
    e.preventDefault();
    if (!email.trim()) return;
    invite.mutate({ email: email.trim(), role }, { onSuccess: (r) => { setEmail(''); onSent(r); } });
  };
  const unconfirmed = invite.error?.code === 'email_not_verified';
  return (
    <>
    <form className="stack-sm" onSubmit={submit}>
      <div className="inline-form">
        <Field label={tx('Invite by email')}>
          {(p) => <input className="input" type="email" autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} {...p} />}
        </Field>
        <Field label={tx('Role')}>
          {(p) => <select className="select" value={role} onChange={(e) => setRole(e.target.value)} {...p}>{GIVEN.map((r) => <option key={r} value={r}>{roleName(r)}</option>)}</select>}
        </Field>
        <Button type="submit" variant="primary" icon={UserPlus} loading={invite.isPending} disabled={!email.trim()}>{tx('Invite')}</Button>
      </div>
      {invite.isError && !unconfirmed && <Notice tone="fail">{invite.error.message}</Notice>}
    </form>
    {unconfirmed && <ConfirmFirst message={invite.error.message} onConfirmed={invite.reset} />}
    </>
  );
}

/** The link works only for the invited email, so the owner may also pass it on by hand. */
function InviteSent({ invite }) {
  const { toast } = useToast();
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(invite.accept_url);
      toast(tx('Link copied'));
    } catch { toast(tx('Copy the link by selecting it.'), 'error'); }
  };
  return (
    <Notice tone={invite.email_sent ? 'pass' : 'warn'} action={<Button size="sm" icon={Copy} onClick={copy}>{tx('Copy link')}</Button>}>
      {invite.email_sent ? tx('Invite sent to {email}.', { email: invite.email }) : tx('The email to {email} was not sent. Share this link with them yourself.', { email: invite.email })}
      {!invite.email_sent && <span className="block xsmall break">{invite.accept_url}</span>}
    </Notice>
  );
}

function RemoveDialog({ member, onClose }) {
  const remove = useRemoveMember();
  const { toast } = useToast();
  return (
    <Dialog open onClose={onClose} title={tx('Remove {name}?', { name: member.name })}
      footer={<>
        <Button variant="ghost" onClick={onClose}>{tx('Cancel')}</Button>
        <Button variant="danger" loading={remove.isPending} onClick={() => remove.mutate(member.user_id, {
          onSuccess: () => { toast(tx('{name} removed', { name: member.name })); onClose(); }, onError: (e) => toast(e.message, 'error'),
        })}>{tx('Remove')}</Button>
      </>}>
      <p>{tx('They lose access to this company at once. Tenders assigned to them become unassigned; their notes stay.')}</p>
    </Dialog>
  );
}

function Leave({ company }) {
  const [open, setOpen] = useState(false);
  const leave = useLeaveCompany();
  return (
    <>
      <div className="row"><Button size="sm" variant="ghost" onClick={() => setOpen(true)}>{tx('Leave this company')}</Button></div>
      <Dialog open={open} onClose={() => setOpen(false)} title={company ? tx('Leave {company}?', { company }) : tx('Leave this company?')}
        footer={<>
          <Button variant="ghost" onClick={() => setOpen(false)}>{tx('Stay')}</Button>
          <Button variant="danger" loading={leave.isPending || leave.isSuccess} onClick={() => leave.mutate()}>{tx('Leave')}</Button>
        </>}>
        <p>{tx('You lose access to its tenders, papers and credits. To come back you need a new invite.')}</p>
        {leave.isError && <Notice tone="fail">{leave.error.message}</Notice>}
      </Dialog>
    </>
  );
}
