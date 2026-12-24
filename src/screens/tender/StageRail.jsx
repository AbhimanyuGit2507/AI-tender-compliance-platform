import { Check, Lock } from 'lucide-react';
import { useCredits } from '../../data/hooks';
import { stageState } from '../../lib/costState';

const STAGES = [
  { key: 'estimate', label: 'Estimate' },
  { key: 'read', label: 'Read' },
  { key: 'eligibility', label: 'Eligibility' },
  { key: 'bid_file', label: 'Bid file & final check', short: 'Bid file' },
];

/** Estimate → Read → Eligibility → Bid file & final check, with what each stage costs. */
export function StageRail({ t }) {
  const credits = useCredits();
  const ctx = { costs: { ...credits.data?.costs, ...t.costs }, dailyFree: credits.data?.dailyFreeAvailable };
  const states = STAGES.map((s) => ({ ...s, ...stageState(s.key, t, ctx) }));
  const next = states.findIndex((s) => !s.done);
  return (
    <ol className="stage-rail" aria-label="Tender stages and what they cost">
      {states.map((s, i) => (
        <li key={s.key} className={`sr-step ${s.done ? 'is-done' : i === next ? 'is-next' : 'is-locked'}`} aria-current={i === next ? 'step' : undefined}>
          <span className="sr-dot" aria-hidden="true">{s.done ? <Check /> : i === next ? i + 1 : <Lock />}</span>
          <span className="sr-text">
            <span className="sr-label">{s.short ? <><span className="sr-long">{s.label}</span><span className="sr-short">{s.short}</span></> : s.label}</span>
            <span className="sr-state">{s.text}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}
