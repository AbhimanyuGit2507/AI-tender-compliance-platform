import { Check, Lock } from 'lucide-react';
import { useCredits } from '../../data/hooks';
import { stageState } from '../../lib/costState';
import { msg, tx } from '../../lib/i18n';

const STAGES = [
  { key: 'estimate', label: msg('Estimate') },
  { key: 'read', label: msg('Read') },
  { key: 'eligibility', label: msg('Eligibility') },
  { key: 'bid_file', label: msg('Bid file & final check'), short: msg('Bid file') },
];

/** Estimate → Read → Eligibility → Bid file & final check, with what each stage costs. */
export function StageRail({ t }) {
  const credits = useCredits();
  const ctx = { costs: { ...credits.data?.costs, ...t.costs }, dailyFree: credits.data?.dailyFreeAvailable };
  const states = STAGES.map((s) => ({ ...s, ...stageState(s.key, t, ctx) }));
  const next = states.findIndex((s) => !s.done);
  return (
    <ol className="stage-rail" aria-label={tx('Tender stages and what they cost')}>
      {states.map((s, i) => (
        <li key={s.key} className={`sr-step ${s.done ? 'is-done' : i === next ? 'is-next' : 'is-locked'}`} aria-current={i === next ? 'step' : undefined}>
          <span className="sr-dot" aria-hidden="true">{s.done ? <Check /> : i === next ? i + 1 : <Lock />}</span>
          <span className="sr-text">
            <span className="sr-label">{s.short ? <><span className="sr-long">{tx(s.label)}</span><span className="sr-short">{tx(s.short)}</span></> : tx(s.label)}</span>
            <span className="sr-state">{s.text}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}
