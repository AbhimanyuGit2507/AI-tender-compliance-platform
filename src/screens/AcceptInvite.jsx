import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { MailX, Users } from 'lucide-react';
import { Button, EmptyState, ErrorState, Notice, SkeletonList } from '../ui';
import { ConfirmFirst } from './billing/WelcomeCredits';
import { ROLE, useAcceptInvite, useInvitePreview } from '../data/platform';
import { useAuth } from '../context/AuthContext';
import { useTitle } from '../lib/useTitle';

const CLOSED = ['invite_not_found', 'invite_expired', 'invite_other_email', 'validation_error'];

/** Opened from the invite email, after signing in. */
export default function AcceptInvite() {
  useTitle('Join a company');
  const [params] = useSearchParams();
  const token = params.get('token') || '';
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const invite = useInvitePreview(token);
  const accept = useAcceptInvite();
  const home = <Button as={Link} to="/today">Go to Today</Button>;

  let body;
  if (!token) body = <EmptyState icon={MailX} title="This link is incomplete" actions={home}>Open the link from the invite email again.</EmptyState>;
  else if (invite.isLoading) body = <SkeletonList rows={1} h={180} />;
  else if (invite.isError && CLOSED.includes(invite.error.code)) {
    const other = invite.error.code === 'invite_other_email';
    const signOut = () => { logout(); navigate(`/login?next=${encodeURIComponent(`/invite?token=${token}`)}`); };
    body = (
      <EmptyState icon={MailX} title={other ? 'This invite is for another email' : 'This invite can’t be used'}
        actions={<>{other && <Button variant="primary" onClick={signOut}>Sign in with that email</Button>}{home}</>}>
        {invite.error.code === 'validation_error' ? 'The link is damaged. Open it from the email again.' : invite.error.message} {other && `You are signed in as ${user?.email}.`}
      </EmptyState>
    );
  } else if (invite.isError) body = <ErrorState error={invite.error} onRetry={invite.refetch} />;
  else {
    const { company_name: company, role, invited_by: by } = invite.data;
    body = (
      <section className="panel panel-pad stack" aria-labelledby="inv-title">
        <Users aria-hidden="true" />
        <h2 id="inv-title">Join {company}</h2>
        <p>{by ? `${by} invited you` : 'You are invited'} to work on tenders for {company} as {ROLE[role]?.label.toLowerCase() || role}. {ROLE[role]?.what}</p>
        <p className="small muted">Your own company stays as it is. Switch between them from the account menu.</p>
        {accept.error?.code === 'email_not_verified' ? <ConfirmFirst message={accept.error.message} onConfirmed={() => accept.mutate(token)} />
          : accept.isError && <Notice tone="fail">{accept.error.message}</Notice>}
        <div className="row">
          <Button variant="primary" loading={accept.isPending || accept.isSuccess} onClick={() => accept.mutate(token)}>Accept and open</Button>
          <Button as={Link} to="/today" variant="ghost">Not now</Button>
        </div>
      </section>
    );
  }
  return <div className="page page-narrow">{body}</div>;
}
