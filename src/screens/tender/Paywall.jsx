import { Link } from 'react-router-dom';
import { Button, Working, useToast } from '../../ui';
import { useCredits } from '../../data/hooks';
import { costState } from '../../lib/costState';
import { tx, txCredits } from '../../lib/i18n';
import { EmptyProfileNotice, useMissingPapers } from '../shared/SpendDialog';

/** What you get, what it costs, one button. Used by Eligibility and Bid file tabs. With empty company details it says so first. */
export function Paywall({ title, points, costKey, action, label, anyway, pending, icon, working, costs }) {
  const credits = useCredits();
  const { toast } = useToast();
  const missing = useMissingPapers(costKey);
  // Shown only for a stage that isn't paid yet, so this is always "N credits, refunded if it fails".
  const cost = costState(costKey, { costs: { ...credits.data?.costs, ...costs } });
  const balance = credits.data?.balance;
  const short = typeof cost.credits === 'number' && typeof balance === 'number' && balance < cost.credits;

  return (
    <section className="panel panel-pad paywall">
      <h2>{title}</h2>
      <ul>{points.map((p) => <li key={p}>{p}</li>)}</ul>
      {missing && !pending && <EmptyProfileNotice stage={costKey} missing={missing} className="mb-4" />}
      <div className="row">
        {missing && !pending && <Button as={Link} to={missing.to} variant="primary" size="lg">{missing.waiting ? tx('Confirm details') : tx('Add company details')}</Button>}
        {!pending && <Button
          variant={missing ? 'secondary' : 'primary'}
          size="lg"
          icon={icon}
          cost={cost}
          onClick={() => action(Boolean(missing)).catch((e) => e?.status !== 402 && toast(e.message, 'error'))}
        >
          {missing ? anyway : label}
        </Button>}
        {typeof balance === 'number' && (
          <span className="small muted">{tx('You have {count}.', { count: txCredits(balance) })}{short && <> <Link to="/billing">{tx('Buy credits')}</Link></>}</span>
        )}
      </div>
      {pending && <div className="mt-4"><Working {...working} note={tx('Keep this page open. If it fails, your credits come back.')} /></div>}
    </section>
  );
}
