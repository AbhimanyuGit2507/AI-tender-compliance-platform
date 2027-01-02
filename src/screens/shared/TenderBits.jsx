import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Loader2, AlertCircle, Download, ShieldCheck, FileStack, RotateCcw, Languages } from 'lucide-react';
import { Badge, Button, Dialog, Field, VerdictStamp, useToast } from '../../ui';
import { formatINR, parseINR } from '../../lib/format';
import { costState, costText } from '../../lib/costState';
import { BID_STAGES, nextAction, useCompileBid, useCredits, useIsMaking, useRunEligibility, useUpdateTender } from '../../data/hooks';
import { useCan } from '../../data/platform';
import { useShell } from '../../app/shellContext';
import { tx } from '../../lib/i18n';
import { SpendDialog } from './SpendDialog';

/** Verdict or processing state for a tender. */
export function TenderStatus({ tender, size = 'sm' }) {
  if (tender.processing) return <Badge icon={Loader2} tone="navy"><span className="num">{tx('Reading…')}{tender.progress ? ` ${tender.progress.percent}%` : ''}</span></Badge>;
  if (tender.needsLanguage) return <Badge icon={Languages} tone="warn">{tx('Choose language')}</Badge>;
  if (tender.notRead) return <Badge>{tx('Not read yet')}</Badge>;
  if (tender.failed) return <Badge icon={AlertCircle} tone="fail">{tx('Couldn’t read')}</Badge>;
  if (!tender.unlocked.includes('eligibility')) return <span title={tx('Eligibility not verified yet. Check eligibility to read every clause against your papers.')}><Badge>{tx('Not checked')}</Badge></span>;
  return <span title={tx('Verified · full NIT + your papers')}><VerdictStamp verdict={tender.verdict || 'NOT_CHECKED'} size={size} /></span>;
}

export function StageSelect({ tender, compact }) {
  const can = useCan();
  const update = useUpdateTender();
  const { toast } = useToast();
  const [pending, setPending] = useState(null); // 'won' | 'lost' while the result dialog is open

  if (!can.edit) return <Badge>{tx(BID_STAGES.find((s) => s.id === tender.stage)?.label || tender.stage)}</Badge>;

  const move = (stage, outcome) => {
    const label = tx(BID_STAGES.find((s) => s.id === stage)?.label);
    update.mutate(
      { id: tender.id, patch: outcome ? { bid_stage: stage, outcome } : { bid_stage: stage } },
      {
        onSuccess: () => { setPending(null); toast(tx('Moved to {label}', { label })); },
        onError: (err) => toast(err.message, 'error'),
      },
    );
  };

  return (
    <>
      <select
        className="select stage-select"
        aria-label={tx('Stage for {title}', { title: tender.title })}
        value={tender.stage}
        data-compact={compact || undefined}
        disabled={update.isPending}
        onClick={(e) => e.stopPropagation()}
        onChange={(e) => (['won', 'lost'].includes(e.target.value) ? setPending(e.target.value) : move(e.target.value))}
      >
        {BID_STAGES.map((s) => <option key={s.id} value={s.id}>{tx(s.label)}</option>)}
      </select>
      {pending && (
        <OutcomeDialog
          tender={tender}
          stage={pending}
          saving={update.isPending}
          onClose={() => setPending(null)}
          onSave={(outcome) => move(pending, outcome)}
        />
      )}
    </>
  );
}

/** Record the result of a bid. Every field is optional: a contractor may not know the L1 yet. */
export function OutcomeDialog({ tender, stage, editing, saving, onClose, onSave }) {
  const prev = tender.outcome || {};
  const [rank, setRank] = useState(prev.rank ?? (stage === 'won' ? '1' : ''));
  const [ours, setOurs] = useState(prev.our_quote_inr ? String(prev.our_quote_inr) : '');
  const [l1, setL1] = useState(prev.winning_quote_inr ? String(prev.winning_quote_inr) : '');
  const [remarks, setRemarks] = useState(prev.remarks || '');
  const [tried, setTried] = useState(false);
  const unclear = (text) => tried && text.trim() && parseINR(text) === null ? tx('Write an amount like ₹50 L or ₹2 Cr.') : undefined;
  const oursN = parseINR(ours);
  const l1N = stage === 'won' ? oursN : parseINR(l1);
  const gap = stage === 'lost' && oursN && l1N ? ((oursN - l1N) / l1N) * 100 : null;
  const vsEstimate = l1N && tender.value ? ((l1N - tender.value) / tender.value) * 100 : null;

  const save = () => {
    setTried(true);
    if ([ours, stage === 'lost' ? l1 : ''].some((text) => text.trim() && parseINR(text) === null)) return;
    onSave({
      rank: rank ? Number(rank) : null,
      our_quote_inr: oursN || null,
      winning_quote_inr: l1N || null,
      remarks: remarks.trim() || null,
    });
  };

  return (
    <Dialog
      open
      onClose={onClose}
      title={stage === 'won' && !editing ? tx('You won this tender') : tx('Record the result')}
      description={tx('Optional. Recording prices shows you how far from L1 you bid, so you can price the next one better.')}
      footer={
        <>
          {editing
            ? <Button variant="ghost" onClick={onClose}>{tx('Cancel')}</Button>
            : <Button variant="ghost" onClick={() => onSave(null)}>{tx('Skip')}</Button>}
          <Button variant="primary" loading={saving} onClick={save}>{tx('Save result')}</Button>
        </>
      }
    >
      <div className="stack">
        <div className="form-grid">
          <Field label={tx('Your quoted price')} hint={oursN ? formatINR(oursN) : tx('e.g. 1.42 cr')} error={unclear(ours)}>
            {(p) => <input className="input" inputMode="decimal" value={ours} onChange={(e) => setOurs(e.target.value)} {...p} />}
          </Field>
          {stage === 'lost' && (
            <Field label={tx('L1 (lowest) price')} term="l1" hint={l1N ? formatINR(l1N) : tx('From the financial bid opening')} error={unclear(l1)}>
              {(p) => <input className="input" inputMode="decimal" value={l1} onChange={(e) => setL1(e.target.value)} {...p} />}
            </Field>
          )}
          {stage === 'lost' && (
            <Field label={tx('Your rank')} hint={tx('For L2 write 2, for L3 write 3')}>
              {(p) => <input className="input" inputMode="numeric" value={rank} onChange={(e) => setRank(e.target.value.replace(/\D/g, '').slice(0, 3))} {...p} />}
            </Field>
          )}
        </div>
        {(gap !== null || vsEstimate !== null) && (
          <p className="small muted">
            {gap !== null && `${tx(gap >= 0 ? 'You were {gap}% above L1.' : 'You were {gap}% below L1.', { gap: Math.abs(gap).toFixed(1) })} `}
            {vsEstimate !== null && tx(stage === 'won' ? (vsEstimate >= 0 ? 'The winning price was {gap}% above the estimate.' : 'The winning price was {gap}% below the estimate.') : (vsEstimate >= 0 ? 'The L1 price was {gap}% above the estimate.' : 'The L1 price was {gap}% below the estimate.'), { gap: Math.abs(vsEstimate).toFixed(1) })}
          </p>
        )}
        <Field label={tx('Notes')} hint={tx('Who won, why you lost, anything to remember')}>
          {(p) => <textarea className="textarea" rows={3} value={remarks} onChange={(e) => setRemarks(e.target.value)} {...p} />}
        </Field>
      </div>
    </Dialog>
  );
}

/** The single primary next step for a tender (UX_SPEC §3.8 header table). */
export function NextActionButton({ tender, size, variant = 'primary', onDownload }) {
  const navigate = useNavigate();
  const { openAddTender } = useShell();
  const credits = useCredits();
  const eligibility = useRunEligibility(tender.id);
  const compile = useCompileBid(tender.id);
  const making = { eligibility: useIsMaking(tender.id, 'eligibility'), bid_file: useIsMaking(tender.id, 'bid_file') };
  const can = useCan();
  const { toast } = useToast();
  const [asking, setAsking] = useState(false);
  const action = nextAction(tender);
  if (!action || action.key === 'wait' || (!can.edit && action.key !== 'download')) return null;
  const costs = { ...credits.data?.costs, ...tender.costs };
  // Compact in-button cost; the full note is in the title here and spelled out by the tender's stage rail.
  const costFor = (key) => {
    const c = costState(key, { costs, unlocked: tender.unlocked });
    return { cost: c, costNote: false, title: costText(c) };
  };

  if (action.key === 'language') {
    return <Button size={size} variant={variant} icon={Languages} onClick={() => navigate(`/tenders/${tender.id}/overview`)}>{tx('Choose language')}</Button>;
  }
  if (action.key === 'read') {
    return <Button size={size} variant={variant} onClick={() => navigate(`/tenders/${tender.id}/overview`)}>{tx('Read this tender')}</Button>;
  }
  if (action.key === 'reupload') {
    return <Button size={size} variant={variant} icon={RotateCcw} onClick={openAddTender}>{tx('Upload again')}</Button>;
  }
  // These two spend credits, and after a check the second takes the place of the first: never on one click.
  const PAID = {
    eligibility: { run: eligibility, icon: ShieldCheck, label: tx('Check eligibility'), busy: tx('Checking eligibility…'), done: tx('Eligibility checked'), tab: 'eligibility' },
    bid_file: { run: compile, icon: FileStack, label: tx('Make bid file'), busy: tx('Making bid file…'), done: tx('Bid file made'), tab: 'bid-file' },
  };
  const paid = PAID[action.key];
  if (paid) {
    return (
      <>
        <Button
          size={size}
          variant={variant}
          icon={paid.icon}
          {...costFor(action.key)}
          loading={making[action.key]}
          busyLabel={paid.busy}
          onClick={(e) => { e.stopPropagation(); setAsking(action.key); }}
        >
          {paid.label}
        </Button>
        {asking === action.key && (
          <SpendDialog
            stage={action.key}
            tender={tender}
            pending={making[action.key]}
            onClose={() => setAsking(false)}
            onGo={async (withoutPapers) => {
              await paid.run.mutateAsync(withoutPapers);
              toast(paid.done);
              navigate(`/tenders/${tender.id}/${paid.tab}`);
            }}
          />
        )}
      </>
    );
  }
  return (
    <Button
      size={size}
      variant={variant}
      icon={Download}
      onClick={(e) => {
        e.stopPropagation();
        if (onDownload) onDownload();
        else navigate(`/tenders/${tender.id}/bid-file`);
      }}
    >
      {tx('Download bid file')}
    </Button>
  );
}
