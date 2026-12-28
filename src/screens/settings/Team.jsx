import { useState } from 'react';
import { useMutation } from '@tanstack/react-query';
import { Copy, UserPlus } from 'lucide-react';
import { Badge, Button, Dialog, ErrorState, Field, Notice, SkeletonList, useToast } from '../../ui';
import {
  ROLE, useChangeRole, useInvite, useLeaveCompany, useRemoveMember, useResendInvite, useRevokeInvite, useTeam,
} from '../../data/platform';
import { formatDate } from '../../lib/format';
import api from '../../services/api';
import { ConfirmDialog } from '../billing/WelcomeCredits';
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
  else if (team.isError) body = <ErrorState title="Your team didn’t load." error={team.error} onRetry={team.refetch} />;
  else {
    const { members, invites, can_manage: manages, your_role: role } = team.data;
    body = (
      <>
        <ul className="line-list">
          {members.map((m) => (
            <li key={m.user_id}>
              <span className="grow"><span className="strong">{m.name}</span>{m.is_you && ' (you)'}<span className="block xsmall muted">{m.email}</span></span>
              {manages && m.role !== 'owner' && !m.is_you ? (
                <>
                  <select className="select" aria-label={`Role of ${m.name}`} value={m.role} disabled={change.isPending}
                    onChange={(e) => change.mutate({ id: m.user_id, role: e.target.value }, { onSuccess: () => toast('Role changed'), onError: failed })}>
                    {GIVEN.map((r) => <option key={r} value={r}>{ROLE[r].label}</option>)}
                  </select>
                  <Button size="sm" variant="ghost" onClick={() => setRemoving(m)} aria-label={`Remove ${m.name}`}>Remove</Button>
                </>
              ) : <Badge>{ROLE[m.role]?.label || m.role}</Badge>}
            </li>
          ))}
          {invites.map((i) => (
            <li key={i.id}>
              <span className="grow"><span className="break">{i.email}</span>
                <span className={`block xsmall ${i.expired ? 'text-warn' : 'muted'}`}>
                  Invited as {ROLE[i.role].label.toLowerCase()} · {i.expired ? 'invite expired' : `valid until ${formatDate(i.expires_at)}`}
                </span>
              </span>
              <Button size="sm" loading={resend.isPending && resend.variables === i.id} aria-label={`Send the invite to ${i.email} again`}
                onClick={() => resend.mutate(i.id, { onSuccess: setLink, onError: failed })}>Send again</Button>
              <Button size="sm" variant="ghost" aria-label={`Cancel the invite to ${i.email}`}
                onClick={() => revoke.mutate(i.id, { onSuccess: () => { setLink(null); toast('Invite cancelled'); }, onError: failed })}>Cancel</Button>
            </li>
          ))}
        </ul>
        {link && <InviteSent invite={link} />}
        {manages && <InviteForm onSent={setLink} />}
        <details className="small">
          <summary>What each role can do</summary>
          <ul>{Object.values(ROLE).map((r) => <li key={r.label}><span className="strong">{r.label}:</span> {r.what}</li>)}</ul>
        </details>
        {role !== 'owner' && <Leave company={company} />}
      </>
    );
  }
  return (
    <section className="panel" aria-labelledby="st-team">
      <div className="panel-head"><h2 id="st-team">People in {company || 'your company'}</h2></div>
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
        <Field label="Invite by email">
          {(p) => <input className="input" type="email" autoComplete="off" value={email} onChange={(e) => setEmail(e.target.value)} {...p} />}
        </Field>
        <Field label="Role">
          {(p) => <select className="select" value={role} onChange={(e) => setRole(e.target.value)} {...p}>{GIVEN.map((r) => <option key={r} value={r}>{ROLE[r].label}</option>)}</select>}
        </Field>
        <Button type="submit" variant="primary" icon={UserPlus} loading={invite.isPending} disabled={!email.trim()}>Invite</Button>
      </div>
      {invite.isError && !unconfirmed && <Notice tone="fail">{invite.error.message}</Notice>}
    </form>
    {unconfirmed && <ConfirmFirst message={invite.error.message} onConfirmed={invite.reset} />}
    </>
  );
}

function ConfirmFirst({ message, onConfirmed }) {
  const [sentTo, setSentTo] = useState(null);
  const send = useMutation({ mutationFn: () => api.sendConfirmCode(), onSuccess: (r) => setSentTo(r.email) });
  return (
    <>
      <Notice tone="warn" action={<Button size="sm" loading={send.isPending} onClick={() => send.mutate()}>Send code</Button>}>
        {message}
        {send.isError && <span className="field-error" role="alert"> {send.error.message}</span>}
      </Notice>
      {sentTo && <ConfirmDialog email={sentTo} onConfirmed={onConfirmed} onClose={() => setSentTo(null)} />}
    </>
  );
}

/** The link works only for the invited email, so the owner may also pass it on by hand. */
function InviteSent({ invite }) {
  const { toast } = useToast();
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(invite.accept_url);
      toast('Link copied');
    } catch { toast('Copy the link by selecting it.', 'error'); }
  };
  return (
    <Notice tone={invite.email_sent ? 'pass' : 'warn'} action={<Button size="sm" icon={Copy} onClick={copy}>Copy link</Button>}>
      {invite.email_sent ? `Invite sent to ${invite.email}.` : `The email to ${invite.email} was not sent. Share this link with them yourself.`}
      {!invite.email_sent && <span className="block xsmall break">{invite.accept_url}</span>}
    </Notice>
  );
}

function RemoveDialog({ member, onClose }) {
  const remove = useRemoveMember();
  const { toast } = useToast();
  return (
    <Dialog open onClose={onClose} title={`Remove ${member.name}?`}
      footer={<>
        <Button variant="ghost" onClick={onClose}>Cancel</Button>
        <Button variant="danger" loading={remove.isPending} onClick={() => remove.mutate(member.user_id, {
          onSuccess: () => { toast(`${member.name} removed`); onClose(); }, onError: (e) => toast(e.message, 'error'),
        })}>Remove</Button>
      </>}>
      <p>They lose access to this company at once. Tenders assigned to them become unassigned; their notes stay.</p>
    </Dialog>
  );
}

function Leave({ company }) {
  const [open, setOpen] = useState(false);
  const leave = useLeaveCompany();
  return (
    <>
      <div className="row"><Button size="sm" variant="ghost" onClick={() => setOpen(true)}>Leave this company</Button></div>
      <Dialog open={open} onClose={() => setOpen(false)} title={`Leave ${company || 'this company'}?`}
        footer={<>
          <Button variant="ghost" onClick={() => setOpen(false)}>Stay</Button>
          <Button variant="danger" loading={leave.isPending || leave.isSuccess} onClick={() => leave.mutate()}>Leave</Button>
        </>}>
        <p>You lose access to its tenders, papers and credits. To come back you need a new invite.</p>
        {leave.isError && <Notice tone="fail">{leave.error.message}</Notice>}
      </Dialog>
    </>
  );
}
