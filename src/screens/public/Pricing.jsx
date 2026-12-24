import { Link } from 'react-router-dom';
import { Wallet } from 'lucide-react';
import { EmptyState, ErrorState, SkeletonList } from '../../ui';
import { DEFAULT_COSTS, LANGUAGE_COSTS, useCredits, usePlans } from '../../data/hooks';
import { useAuth } from '../../context/AuthContext';
import { useTitle } from '../../lib/useTitle';
import { formatCredits, formatINR } from '../../lib/format';
import PublicLayout, { SUPPORT_EMAIL } from './PublicLayout';

// Prices come from the server (/api/plans/credits `costs`); guests see the shared fallback in data/tender.js.
const COSTS = [
  { key: 'documents', what: 'Download a live tender’s documents', note: 'Every file of one tender. Viewing the listing is free. Counts toward reading it.' },
  { key: 'read', what: 'Read a tender', note: 'Summary, key dates, EMD and documents asked for, with page numbers. First read every day is free.' },
  { key: 'eligibility', what: 'Check eligibility', note: 'Every eligibility rule checked against your company papers.' },
  { key: 'bid_file', what: 'Make the bid file', note: 'Filled forms, cover letter and document checklist.' },
  { key: 'question', what: 'Ask a question', note: 'An answer that quotes the page it came from.' },
];

function planList(data) {
  if (Array.isArray(data)) return data;
  if (Array.isArray(data?.plans)) return data.plans;
  return [];
}

function priceNote() {
  return 'Final price · No GST';
}

function Packs({ languages = false }) {
  const { data, isLoading, error, refetch } = usePlans({ languages: true });
  if (isLoading) return <SkeletonList rows={3} h={140} />;
  if (error) return <ErrorState title="Credit packs didn’t load." error={error} onRetry={() => refetch()} />;
  const plans = planList(data).filter((p) => Boolean(p.language_pack) === languages);
  if (!plans.length) {
    return (
      <EmptyState icon={Wallet} title="No credit packs are listed right now.">
        Write to <a href={`mailto:${SUPPORT_EMAIL}`}>{SUPPORT_EMAIL}</a> and we’ll help you buy credits.
      </EmptyState>
    );
  }
  return (
    <ul className="pub-packs">
      {plans.map((p) => {
        const validity = p.validity_days ?? p.validity;
        return (
          <li key={p.tier_id || p.id || p.name} className="panel panel-pad pub-pack">
            <h3>{p.name}</h3>
            {p.price_inr != null && (
              <p className="pub-pack-price">
                <span className="money">{formatINR(p.price_inr)}</span>
                <span className="small muted">{priceNote()}</span>
              </p>
            )}
            <dl className="pub-pack-facts small">
              {p.credits != null && <div><dt>Credits</dt><dd className="num">{formatCredits(p.credits)}</dd></div>}
              {validity != null && <div><dt>Valid for</dt><dd>{typeof validity === 'number' ? `${validity} days` : validity}</dd></div>}
            </dl>
          </li>
        );
      })}
    </ul>
  );
}

export default function Pricing() {
  useTitle('Pricing');
  const { isAuthenticated } = useAuth();
  const credits = useCredits({ enabled: Boolean(isAuthenticated) });
  const costs = credits.data?.costs || DEFAULT_COSTS;
  const languageCosts = credits.data?.languageCosts || LANGUAGE_COSTS;
  const plans = usePlans({ languages: true });
  const languagePacks = planList(plans.data).some((p) => p.language_pack);
  const cta = isAuthenticated
    ? <Link to="/billing" className="btn btn-primary btn-lg">Buy credits</Link>
    : <Link to="/signup" className="btn btn-primary btn-lg">Create free account</Link>;

  return (
    <PublicLayout>
      <div className="pub-wrap pub-page">
        <header className="pub-page-head">
          <h1>Pricing</h1>
          <p className="pub-lead">Pay per tender with credits. No subscription, no monthly fee. Each button shows its price before you click.</p>
          <div className="row">{cta}</div>
        </header>

        <section className="pub-block" aria-labelledby="costs-title">
          <h2 id="costs-title">What a credit buys</h2>
          <div className="panel table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Step</th>
                  <th scope="col" className="right">Cost</th>
                  <th scope="col">What you get</th>
                </tr>
              </thead>
              <tbody>
                {COSTS.map((c) => (
                  <tr key={c.what}>
                    <th scope="row" className="pub-th-row">{c.what}</th>
                    <td className="right num nowrap">{formatCredits(costs[c.key])}</td>
                    <td className="muted">{c.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ul className="pub-ticks small">
            <li>You pay for each step of a tender once. Opening it again later costs nothing.</li>
            <li>Your first tender read every day is free.</li>
            <li>If we can’t read your document, the credits come back automatically.</li>
          </ul>
        </section>

        <section className="pub-block" aria-labelledby="packs-title">
          <h2 id="packs-title">Credit packs</h2>
          <p className="muted">Buy credits after you create your account. Payment by UPI, card or net banking through Razorpay. You get an invoice for every purchase.</p>
          <Packs />
          <p className="small muted">
            Purchased credits can’t be refunded, except for duplicate or failed payments. See the <Link to="/refunds">refund policy</Link>.
          </p>
        </section>

        {languagePacks && (
          <section className="pub-block" aria-labelledby="language-title">
            <h2 id="language-title">Tenders in Indian languages</h2>
            <p className="muted">
              For notices in Hindi, Marathi, Gujarati, Tamil, Telugu, Kannada, Malayalam, Bengali, Punjabi, Odia or Assamese.
              They cost 20% more: {languageCosts.read} credits to read, {languageCosts.eligibility} to check eligibility and {languageCosts.bid_file} for
              the bid file. We ask you before charging the extra.
            </p>
            <Packs languages />
            <p className="small muted">These packs cover the same number of such tenders as the single, 5-tender and 15-tender packs above. Any credits work for any tender.</p>
          </section>
        )}

        <section className="pub-block pub-cta-row" aria-label="Get started">
          <p className="strong">Start with a free account. Your first tender read every day costs nothing.</p>
          {cta}
        </section>
      </div>
    </PublicLayout>
  );
}
