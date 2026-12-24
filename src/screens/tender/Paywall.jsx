import { Link } from 'react-router-dom';
import { Button, Working, useToast } from '../../ui';
import { useCredits } from '../../data/hooks';
import { costState } from '../../lib/costState';
import { tx, txCredits } from '../../lib/i18n';

/** What you get, what it costs, one button. Used by Eligibility and Bid file tabs. */
export function Paywall({ title, points, costKey, action, label, pending, icon, working, costs }) {
  const credits = useCredits();
  const { toast } = useToast();
  // Shown only for a stage that isn't paid yet, so this is always "N credits, refunded if it fails".
  const cost = costState(costKey, { costs: { ...credits.data?.costs, ...costs } });
  const balance = credits.data?.balance;
  const short = typeof cost.credits === 'number' && typeof balance === 'number' && balance < cost.credits;

  return (
    <section className="panel panel-pad paywall">
      <h2>{title}</h2>
      <ul>{points.map((p) => <li key={p}>{p}</li>)}</ul>
      <div className="row">
        {!pending && <Button
          variant="primary"
          size="lg"
          icon={icon}
          cost={cost}
          onClick={() => action().catch((e) => e?.status !== 402 && toast(e.message, 'error'))}
        >
          {label}
        </Button>}
        {typeof balance === 'number' && (
          <span className="small muted">{tx('You have {count}.', { count: txCredits(balance) })}{short && <> <Link to="/billing">{tx('Buy credits')}</Link></>}</span>
        )}
      </div>
      {pending && <div className="mt-4"><Working {...working} note={tx('Keep this page open. If it fails, your credits come back.')} /></div>}
    </section>
  );
}
