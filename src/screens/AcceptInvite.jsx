import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { MailX, Users } from 'lucide-react';
import { Button, EmptyState, ErrorState, Notice, SkeletonList } from '../ui';
import { ConfirmFirst } from './billing/WelcomeCredits';
import { useAcceptInvite, useInvitePreview } from '../data/platform';
import { useAuth } from '../context/AuthContext';
import { tx } from '../lib/i18n';
import { useTitle } from '../lib/useTitle';
import { roleName, roleWhat } from './settings/roles';

const CLOSED = ['invite_not_found', 'invite_expired', 'invite_other_email', 'validation_error'];

/** Opened from the invite email, after signing in. */
export default function AcceptInvite() {
  useTitle(tx('Join a company'));
  const [params] = useSearchParams();
  const token = params.get('token') || '';
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const invite = useInvitePreview(token);
  const accept = useAcceptInvite();
  const home = <Button as={Link} to="/today">{tx('Go to Today')}</Button>;

  let body;
  if (!token) body = <EmptyState icon={MailX} title={tx('This link is incomplete')} actions={home}>{tx('Open the link from the invite email again.')}</EmptyState>;
  else if (invite.isLoading) body = <SkeletonList rows={1} h={180} />;
  else if (invite.isError && CLOSED.includes(invite.error.code)) {
    const other = invite.error.code === 'invite_other_email';
    const signOut = () => { logout(); navigate(`/login?next=${encodeURIComponent(`/invite?token=${token}`)}`); };
    body = (
      <EmptyState icon={MailX} title={other ? tx('This invite is for another email') : tx('This invite can’t be used')}
        actions={<>{other && <Button variant="primary" onClick={signOut}>{tx('Sign in with that email')}</Button>}{home}</>}>
        {invite.error.code === 'validation_error' ? tx('The link is damaged. Open it from the email again.') : invite.error.message} {other && tx('You are signed in as {email}.', { email: user?.email })}
      </EmptyState>
    );
  } else if (invite.isError) body = <ErrorState error={invite.error} onRetry={invite.refetch} />;
  else {
    const { company_name: company, role, invited_by: by } = invite.data;
    body = (
      <section className="panel panel-pad stack" aria-labelledby="inv-title">
        <Users aria-hidden="true" />
        <h2 id="inv-title">{tx('Join {company}', { company })}</h2>
        <p>{tx(by ? '{by} invited you to work on tenders for {company} as {role}.' : 'You are invited to work on tenders for {company} as {role}.', { by, company, role: roleName(role).toLowerCase() })} {roleWhat(role)}</p>
        <p className="small muted">{tx('Your own company stays as it is. Switch between them from the account menu.')}</p>
        {accept.error?.code === 'email_not_verified' ? <ConfirmFirst message={accept.error.message} onConfirmed={() => accept.mutate(token)} />
          : accept.isError && <Notice tone="fail">{accept.error.message}</Notice>}
        <div className="row">
          <Button variant="primary" loading={accept.isPending || accept.isSuccess} onClick={() => accept.mutate(token)}>{tx('Accept and open')}</Button>
          <Button as={Link} to="/today" variant="ghost">{tx('Not now')}</Button>
        </div>
      </section>
    );
  }
  return <div className="page page-narrow">{body}</div>;
}
