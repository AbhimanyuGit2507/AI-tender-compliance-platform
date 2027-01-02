import { useEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronDown, FileDown, ShieldCheck, Check, X, CircleHelp, Minus, Upload, RefreshCw } from 'lucide-react';
import { Badge, Button, CostNote, EmptyState, ErrorState, Notice, SkeletonList, useToast } from '../../ui';
import { useCompliance, useMaking, useRunEligibility } from '../../data/hooks';
import { useCan } from '../../data/platform';
import { formatINR, formatINRShort } from '../../lib/format';
import { costState } from '../../lib/costState';
import { BUCKETS, groupItems, isDisqualifier, shortfallInr } from '../../lib/eligibility';
import { withoutPath } from '../../lib/verdict';
import { AnswerButtons, Decision, PathToEligible, WhatIf } from './Decision';
import { Paywall } from './Paywall';
import { AddFilesButton } from './AddFilesButton';
import { CitationChip } from './CitationChip';
import { Localized } from './Localized';
import { useTr } from '../../data/localized';
import api from '../../services/api';
import { msg, tx } from '../../lib/i18n';

const RESULT = {
  COMPLIANT: { tone: 'pass', icon: Check, label: msg('Meets') },
  EXEMPTION_AVAILABLE: { tone: 'pass', icon: Check, label: msg('Exempt') },
  PREFERENCE_AVAILABLE: { tone: 'pass', icon: Check, label: msg('Preference applies') },
  NON_COMPLIANT: { tone: 'fail', icon: X, label: msg('Falls short') },
  MISSING: { tone: 'warn', icon: Upload, label: msg('Paper missing') },
  NEEDS_REVIEW: { tone: 'warn', icon: CircleHelp, label: msg('Check yourself') },
  UNVERIFIED: { tone: 'warn', icon: CircleHelp, label: msg('Check yourself') },
  CONFLICTING: { tone: 'warn', icon: CircleHelp, label: msg('Conflicting') },
  NOT_APPLICABLE: { tone: null, icon: Minus, label: msg('Not applicable') },
  SUPERSEDED: { tone: null, icon: Minus, label: msg('Changed by corrigendum') },
};

const FINANCES = ['/company/finances', msg('Update finances')];
const WORKS = ['/company/works', msg('Add completed works')];
const DOCUMENTS = ['/company/documents', msg('Add the paper')];
const SECTION = {
  turnover: FINANCES, net_worth: FINANCES, solvency: FINANCES, bid_capacity: FINANCES, working_capital: FINANCES, profit: FINANCES,
  similar_work: WORKS, experience_years: WORKS, mse_relief: ['/company/details', msg('Update details')], registration: ['/company/details', msg('Update details')],
};
const sectionFor = (kind) => SECTION[kind] || DOCUMENTS;

function required(item) {
  const req = item.requirement;
  if (item.details?.need) return item.details.need;
  if (!req) return '—';
  if (req.numeric_value != null) {
    const v = /inr|rs|₹|rupee/i.test(req.unit || '') || req.numeric_value >= 100000
      ? (/\b(emd|earnest|fee|security deposit|performance security)\b/i.test(req.title || '') ? formatINR : formatINRShort)(req.numeric_value) // what has to be paid, to the rupee
      : `${req.numeric_value}${req.unit ? ` ${req.unit}` : ''}`;
    return `${req.comparator && req.comparator !== '>=' ? `${req.comparator} ` : ''}${v}`;
  }
  return req.normalized_condition || tx('See clause');
}

export function EligibilityTab({ t }) {
  const unlocked = t.unlocked.includes('eligibility');
  const run = useRunEligibility(t.id);
  const { running, live } = useMaking(t.id, 'eligibility');
  const can = useCan();
  const matrix = useCompliance(t.id, unlocked);
  const { toast } = useToast();
  const groups = useMemo(() => withoutPath(groupItems(matrix.data?.items || []), matrix.data?.path), [matrix.data]);
  const rerun = costState('eligibility', { unlocked: t.unlocked });
  const recheck = () => run.mutate(undefined, {
    onSuccess: () => toast(tx('Checked again')),
    onError: (e) => e.status !== 402 && toast(e.message, 'error'),
  });

  // What is on screen is always worked out from today's papers. This also saves it, once, for the tender list. Free.
  const saved = useRef(false);
  const stale = unlocked && Boolean(matrix.data?.needs_recheck);
  const { mutate } = run;
  useEffect(() => {
    if (!stale || saved.current || running || !can.edit) return;
    saved.current = true;
    mutate();
  }, [stale, running, can.edit, mutate]);

  if (t.noConditions) {
    return (
      <EmptyState title={tx('No eligibility clauses found')} actions={<AddFilesButton tenderId={t.id} unlocked={t.unlocked} accept=".pdf,.docx" label={tx('Add another file')} variant="primary" />}>
        {tx('There is nothing to check yet, so we don’t charge for it. Eligibility conditions are often in another file of the tender, such as the detailed notice.')}
      </EmptyState>
    );
  }

  if (!unlocked) {
    return (
      <Paywall
        costs={t.costs}
        title={tx('Find out if you can bid')}
        icon={ShieldCheck}
        points={[
          t.requirementsCount
            ? tx('Every eligibility clause in this tender ({n} found), checked against your company papers.', { n: t.requirementsCount })
            : tx('Every eligibility clause in this tender, checked against your company papers.'),
          tx('For each clause: what is needed, what you have, and the page it comes from.'),
          tx('What to fix when you fall short: which document to add, or a pre-bid question to ask.'),
        ]}
        costKey="eligibility"
        label={tx('Check eligibility')}
        anyway={tx('Check anyway')}
        pending={running}
        working={{ kind: 'eligibility', label: tx('Checking every clause against your company papers'), progress: live || undefined }}
        action={(withoutPapers) => run.mutateAsync(withoutPapers)}
      />
    );
  }

  if (matrix.isLoading) return <SkeletonList rows={6} h={56} />;
  if (matrix.isError) return <ErrorState error={matrix.error} onRetry={matrix.refetch} />;
  const m = matrix.data;
  const total = (m.items || []).length;
  if (!total) {
    return (
      <EmptyState title={tx('No eligibility clauses found')} actions={can.edit && <Button loading={running} busyLabel={tx('Checking again…')} cost={rerun} onClick={recheck}>{tx('Check again')}</Button>}>
        {tx('We didn’t find eligibility conditions in this tender. Read the NIT’s eligibility section yourself before you bid.')}
      </EmptyState>
    );
  }

  const recheckBtn = (size) => can.edit && (
    <Button size={size} icon={RefreshCw} loading={running} busyLabel={tx('Checking again…')} cost={rerun} onClick={recheck}>{tx('Re-check')}</Button>
  );

  const sig = JSON.stringify([m.decision?.headline, m.items.map((i) => [i.requirement?.title, i.rationale, i.details?.how_to_fix]), m.path?.map((p) => p.reading?.check)]);

  return (
    <div className="stack">
      <Localized id={t.id} part="eligibility" sig={sig}>
      {m.decision && (
        <Decision
          verdict={m.eligibility_verdict}
          decision={m.decision}
          fee={t.summary.tender_fee_display}
          actions={(
            <div className="row">
              {recheckBtn('sm')}
              <Button size="sm" icon={FileDown} onClick={() => api.downloadPreBidDocx(t.id).catch((e) => toast(e.message, 'error'))}>
                {tx('Pre-bid questions (Word)')}
              </Button>
            </div>
          )}
        />
      )}
      {m.path?.length > 0 && <PathToEligible tenderId={t.id} path={m.path} routes={m.routes || []} sectionFor={sectionFor} />}
      <WhatIf tenderId={t.id} />

      {BUCKETS.map((b) => {
        const list = groups[b.id];
        if (!list.length) return null;
        const body = (
          <>
            {b.id === 'missing' && m.missing_profile_docs?.length > 0 && (
              <Notice tone="warn" className="bucket-note">
                {tx('Add these to your company papers: {join}.', { join: m.missing_profile_docs.join(', ') })}
              </Notice>
            )}
            <div className="req-head" aria-hidden="true">
              <span>{tx('Requirement')}</span><span>{tx('Required')}</span><span>{b.id === 'gap' ? tx('You have / short by') : tx('You have')}</span><span>{tx('Result')}</span><span />
            </div>
            <div>{list.map((item) => <ReqRow key={item.id} item={item} bucket={b.id} tenderId={t.id} />)}</div>
          </>
        );
        if (b.id === 'na') {
          return (
            <details key={b.id} className="panel bucket bucket-na">
              <summary className="panel-head"><h2>{tx(b.title)} <span className="muted small">({list.length})</span></h2></summary>
              {body}
            </details>
          );
        }
        return (
          <section key={b.id} className={`panel bucket bucket-${b.id}`} aria-labelledby={`bk-${b.id}`}>
            <div className="panel-head">
              <div>
                <h2 id={`bk-${b.id}`}>{tx(b.title)} <span className="muted small">({list.length})</span></h2>
                <p className="xsmall muted">{tx(b.hint)}</p>
              </div>
              {b.id === 'missing' && can.edit && (
                <span className="cta-stack">
                  <Button size="sm" variant="primary" icon={RefreshCw} loading={running} busyLabel={tx('Checking again…')} cost={rerun} costNote={false} onClick={recheck}>{tx('Re-check')}</Button>
                  <CostNote cost={rerun} />
                </span>
              )}
            </div>
            {body}
          </section>
        );
      })}

      <p className="xsmall faint">
        {tx('This check reads the full tender and your company papers. Page references are shown only where we found the quoted text on that page. Confirm the final decision against the tender document before you bid.')}
      </p>
      </Localized>
    </div>
  );
}

function ReqRow({ item, bucket, tenderId }) {
  const tr = useTr();
  const [open, setOpen] = useState(false);
  const req = item.requirement || {};
  const r = RESULT[item.status] || RESULT.UNVERIFIED;
  const d = item.details || {};
  const [to, cta] = sectionFor(d.kind);
  const q = item.pre_bid_query_draft;
  const short = d.shortfall?.text || (shortfallInr(item) != null ? tx('Short by {shortfallInr}', { shortfallInr: formatINRShort(shortfallInr(item)) }) : null);
  const dq = isDisqualifier(item);
  const evidence = Array.isArray(item.evidence) ? item.evidence : [];
  const cite = { page: req.page_number, clause: req.clause_ref, snippet: req.exact_snippet, status: req.citation_status, docId: req.source_doc_id };

  const have = bucket === 'met' && evidence.length
    ? evidence[0].label
    : item.company_value_display || <span className="faint">{tx('Not in your papers')}</span>;

  return (
    <div className={`req-row ${dq ? 'req-dq' : ''}`}>
      <button type="button" className="req-btn" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span>
          <span className="req-title">{tr(req.title) || tx('Requirement')}</span>
          {!req.is_mandatory && <span className="xsmall faint"> {tx('· optional')}</span>}
        </span>
        <span className="req-col">{tr(required(item))}</span>
        <span className="req-col">
          {have}
          {short && <span className="shortfall">{short}</span>}
        </span>
        <span><Badge tone={r.tone} icon={r.icon}>{dq ? tx('Disqualifier') : tx(r.label)}</Badge></span>
        <ChevronDown aria-hidden="true" />
      </button>

      {bucket === 'missing' && (
        <div className="req-inline">
          <Button as={Link} to={to} size="sm" icon={Upload}>{tx(cta)}</Button>
          <CitationChip {...cite} />
        </div>
      )}

      {open && (
        <div className="req-detail">
          <div className="row-between">
            <span className="xsmall faint">{tr(d.kind_label) || req.category}</span>
            {bucket !== 'missing' && <CitationChip {...cite} />}
          </div>
          {bucket === 'met' && evidence.length > 0 && (
            <div className="stack-sm">
              <p className="strong">{tx('Met by')}</p>
              <ul className="evidence">{evidence.map((e) => <li key={e.label}><Check aria-hidden="true" />{e.label}</li>)}</ul>
            </div>
          )}
          {item.rationale && <p><span className="strong">{tx('Why:')} </span>{tr(item.rationale)}</p>}
          {bucket === 'met' && item.user_answer?.answer && <AnswerButtons tenderId={tenderId} requirementId={item.requirement_id} answer={item.user_answer.answer} />}
          {(bucket === 'gap' || bucket === 'missing' || bucket === 'check') && (
            <div className="fix stack-sm">
              <p className="strong">{bucket === 'check' ? tx('What to do') : tx('How to fix')}</p>
              {d.how_to_fix && <p>{tr(d.how_to_fix)}</p>}
              {bucket !== 'missing' && (
                <div className="row">
                  <Button as={Link} to={to} size="sm">{tx(cta)}</Button>
                </div>
              )}
              {d.confirmable && <AnswerButtons tenderId={tenderId} requirementId={item.requirement_id} answer={item.user_answer?.answer} />}
              {q && (
                <details>
                  <summary className="small strong">{tx('Draft pre-bid question')}</summary>
                  <div className="small stack-sm mt-3">
                    <p><span className="muted">{tx('Clause:')}</span> {q.clause_ref}</p>
                    <p><span className="muted">{tx('Current:')}</span> {q.existing_provision}</p>
                    <p><span className="muted">{tx('Request:')}</span> {q.requested_relaxation}</p>
                    <p><span className="muted">{tx('Reason:')}</span> {q.justification}</p>
                  </div>
                </details>
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
