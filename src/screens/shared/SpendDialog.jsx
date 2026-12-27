import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Button, Dialog, Notice, useToast } from '../../ui';
import { useCredits, usePapersFor } from '../../data/hooks';
import { costState } from '../../lib/costState';
import { closingInfo } from '../../lib/format';
import { msg, tx, txCredits } from '../../lib/i18n';

const PAPER = {
  turnover: { label: msg('Turnover'), to: '/company/finances' },
  works: { label: msg('Completed works'), to: '/company/works' },
  net_worth: { label: msg('Net worth or solvency'), to: '/company/finances' },
  registration: { label: msg('GSTIN or PAN'), to: '/company/details' },
};

/** What a paid stage would work from, when the company profile holds none of it; null when there is something. */
export function useMissingPapers(stage) {
  const papers = usePapersFor();
  const p = papers.data?.[stage];
  if (!p || p.ready) return null;
  const waiting = p.waiting?.length > 0;
  return { ...p, waiting, to: waiting ? '/company/documents' : PAPER[p.missing[0]]?.to || '/company/details' };
}

/** Said before anything is charged: with an empty profile there is nothing to compare or fill in. */
export function EmptyProfileNotice({ stage, missing, className }) {
  return (
    <Notice tone="warn" className={className}>
      <p className="strong">{missing.waiting ? tx('Your company details are waiting for your yes') : tx('Your company details are still empty')}</p>
      <p className="small">
        {missing.waiting
          ? tx('We read them from your papers, but they count only after you confirm them.')
          : stage === 'eligibility'
            ? tx('Without them we can list the conditions, but not tell you whether you meet them. Adding them is free.')
            : tx('Without them the forms stay mostly blank. Adding them is free.')}
      </p>
      <p className="small muted">{tx('Missing: {list}.', { list: missing.missing.map((k) => tx(PAPER[k]?.label || k)).join(', ') })}</p>
    </Notice>
  );
}

const TITLE = { eligibility: msg('Check eligibility for {credits}?'), bid_file: msg('Make the bid file for {credits}?') };
const GO = { eligibility: msg('Check eligibility'), bid_file: msg('Make bid file') };
const GO_ANYWAY = { eligibility: msg('Check anyway'), bid_file: msg('Make it anyway') };

/** The question before a one-click button spends credits: what it costs, what is left, and whether it makes sense yet. */
export function SpendDialog({ stage, tender, onClose, onGo, pending }) {
  const credits = useCredits();
  const missing = useMissingPapers(stage);
  const { toast } = useToast();
  const cost = costState(stage, { costs: { ...credits.data?.costs, ...tender.costs }, unlocked: tender.unlocked });
  const balance = credits.data?.balance;
  const known = typeof cost.credits === 'number' && typeof balance === 'number';
  const short = known && balance < cost.credits;
  const [refused, setRefused] = useState(null); // why there is nothing to pay for yet; nothing was charged
  const go = () => onGo(Boolean(missing)).then(onClose, (e) => {
    if (e?.code === 'no_company_papers') return; // the notice above appears once the profile is loaded again
    if (e?.status === 409) { setRefused(e.message); return; }
    onClose();
    if (e?.status !== 402) toast(e.message, 'error');
  });
  return (
    <Dialog
      open
      onClose={pending ? undefined : onClose}
      title={tx(TITLE[stage], { credits: cost.credits == null ? '…' : txCredits(cost.credits) })}
      description={tender.title}
      footer={(
        <>
          <Button variant={missing ? 'secondary' : 'primary'} cost={cost} costNote={false} disabled={Boolean(refused)} loading={pending} busyLabel={tx('Working…')} onClick={go}>
            {tx((missing ? GO_ANYWAY : GO)[stage])}
          </Button>
          {missing && <Button as={Link} to={missing.to} variant="primary" onClick={onClose}>{missing.waiting ? tx('Confirm details') : tx('Add company details')}</Button>}
        </>
      )}
    >
      <div className="stack-sm">
        {refused && <Notice tone="warn">{refused}</Notice>}
        {closingInfo(tender.closingAt).tone === 'closed' && <Notice tone="warn">{tx('The last date for this tender has passed: {when}.', { when: closingInfo(tender.closingAt).when })}</Notice>}
        {missing && <EmptyProfileNotice stage={stage} missing={missing} />}
        {stage === 'bid_file' && !tender.unlocked.includes('eligibility') && !tender.noConditions && (
          <Notice tone="info">{tx('Check eligibility first, so you don’t prepare a bid you can’t submit.')}</Notice>
        )}
        {known && !short && <p>{tx('You have {balance}. After this you have {left}.', { balance: txCredits(balance), left: txCredits(balance - cost.credits) })}</p>}
        {short && <p>{tx('You have {count}.', { count: txCredits(balance) })} <Link to="/billing" onClick={onClose}>{tx('Buy credits')}</Link></p>}
        <p className="small muted">{tx('You pay once for this tender. Doing it again after you change your details is free, and a failure gives the credits back.')}</p>
      </div>
    </Dialog>
  );
}
