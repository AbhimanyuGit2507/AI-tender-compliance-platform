import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronDown, ShieldCheck, Check, X, CircleHelp, Minus, Upload, RefreshCw, BadgeCheck } from 'lucide-react';
import { Badge, Button, CostNote, EmptyState, ErrorState, Notice, SkeletonList, VerdictStamp, useToast } from '../../ui';
import { useCompliance, useRunEligibility } from '../../data/hooks';
import { formatINRShort } from '../../lib/format';
import { costState } from '../../lib/costState';
import { BUCKETS, groupItems, isDisqualifier, shortfallInr } from '../../lib/eligibility';
import { Paywall } from './Paywall';
import { CitationChip } from './CitationChip';
import api from '../../services/api';

const RESULT = {
  COMPLIANT: { tone: 'pass', icon: Check, label: 'Meets' },
  EXEMPTION_AVAILABLE: { tone: 'pass', icon: Check, label: 'Exempt' },
  PREFERENCE_AVAILABLE: { tone: 'pass', icon: Check, label: 'Preference applies' },
  NON_COMPLIANT: { tone: 'fail', icon: X, label: 'Falls short' },
  MISSING: { tone: 'warn', icon: Upload, label: 'Paper missing' },
  NEEDS_REVIEW: { tone: 'warn', icon: CircleHelp, label: 'Check yourself' },
  UNVERIFIED: { tone: 'warn', icon: CircleHelp, label: 'Check yourself' },
  CONFLICTING: { tone: 'warn', icon: CircleHelp, label: 'Conflicting' },
  NOT_APPLICABLE: { tone: null, icon: Minus, label: 'Not applicable' },
  SUPERSEDED: { tone: null, icon: Minus, label: 'Changed by corrigendum' },
};

function companySection(category = '') {
  const c = category.toLowerCase();
  if (/financ|turnover|net.?worth|solvency|capacity/.test(c)) return ['/company/finances', 'Add finances'];
  if (/experience|similar|work|technical|project/.test(c)) return ['/company/works', 'Add completed works'];
  return ['/company/documents', 'Upload document'];
}

function required(req) {
  if (!req) return '—';
  if (req.numeric_value != null) {
    const v = /inr|rs|₹|rupee/i.test(req.unit || '') || req.numeric_value >= 100000
      ? formatINRShort(req.numeric_value)
      : `${req.numeric_value}${req.unit ? ` ${req.unit}` : ''}`;
    return `${req.comparator && req.comparator !== '>=' ? `${req.comparator} ` : ''}${v}`;
  }
  return req.normalized_condition || 'See clause';
}

export function EligibilityTab({ t }) {
  const unlocked = t.unlocked.includes('eligibility');
  const run = useRunEligibility(t.id);
  const matrix = useCompliance(t.id, unlocked);
  const { toast } = useToast();
  const groups = useMemo(() => groupItems(matrix.data?.items || []), [matrix.data]);
  const rerun = costState('eligibility', { unlocked: t.unlocked });
  const recheck = () => run.mutate(undefined, {
    onSuccess: () => toast('Checked again'),
    onError: (e) => e.status !== 402 && toast(e.message, 'error'),
  });

  if (!unlocked) {
    return (
      <Paywall
        title="Find out if you can bid"
        icon={ShieldCheck}
        points={[
          `Every eligibility clause in this tender (${t.requirementsCount || 'all'} found), checked against your company papers.`,
          'For each clause: what is needed, what you have, and the page it comes from.',
          'What to fix when you fall short: which document to add, or a pre-bid question to ask.',
        ]}
        costKey="eligibility"
        label="Check eligibility"
        pending={run.isPending}
        action={() => run.mutateAsync()}
      />
    );
  }

  if (matrix.isLoading) return <SkeletonList rows={6} h={56} />;
  if (matrix.isError) return <ErrorState error={matrix.error} onRetry={matrix.refetch} />;
  const m = matrix.data;
  const total = (m.items || []).length;
  if (!total) {
    return (
      <EmptyState title="No eligibility clauses found" actions={<Button loading={run.isPending} cost={rerun} onClick={recheck}>Check again</Button>}>
        We didn’t find eligibility conditions in this tender. Read the NIT’s eligibility section yourself before you bid.
      </EmptyState>
    );
  }

  const recheckBtn = (size) => (
    <Button size={size} icon={RefreshCw} loading={run.isPending} cost={rerun} onClick={recheck}>Re-check</Button>
  );

  return (
    <div className="stack">
      <section className="panel panel-pad elig-summary">
        <VerdictStamp verdict={m.eligibility_verdict} land />
        <div className="stack-sm">
          <span className="verified-tag"><BadgeCheck aria-hidden="true" />Verified · full NIT + your papers</span>
          <div className="counts" aria-label="Summary">
            <span><b>{groups.gap.length}</b> real gaps</span>
            <span><b>{groups.missing.length}</b> papers missing</span>
            <span><b>{groups.check.length}</b> to check yourself</span>
            <span><b>{groups.met.length}</b> met</span>
          </div>
          {m.disqualification_reasons?.length > 0 && (
            <ul className="small">
              {m.disqualification_reasons.map((r) => <li key={r}>{r}</li>)}
            </ul>
          )}
          <div className="row">
            {recheckBtn('sm')}
            <Button
              size="sm"
              variant="secondary"
              icon={Upload}
              onClick={() => api.downloadPreBidDocx(t.id).catch((e) => toast(e.message, 'error'))}
            >
              Download Pre-Bid Letter (.docx)
            </Button>
            <span className="xsmall faint">Use it after you update your company details.</span>
          </div>
        </div>
      </section>

      {BUCKETS.map((b) => {
        const list = groups[b.id];
        if (!list.length) return null;
        const body = (
          <>
            {b.id === 'missing' && m.missing_profile_docs?.length > 0 && (
              <Notice tone="warn" className="bucket-note">
                Add these to your company papers: {m.missing_profile_docs.join(', ')}.
              </Notice>
            )}
            <div className="req-head" aria-hidden="true">
              <span>Requirement</span><span>Required</span><span>{b.id === 'gap' ? 'You have / short by' : 'You have'}</span><span>Result</span><span />
            </div>
            <div>{list.map((item) => <ReqRow key={item.id} item={item} bucket={b.id} />)}</div>
          </>
        );
        if (b.id === 'na') {
          return (
            <details key={b.id} className="panel bucket bucket-na">
              <summary className="panel-head"><h2>{b.title} <span className="muted small">({list.length})</span></h2></summary>
              {body}
            </details>
          );
        }
        return (
          <section key={b.id} className={`panel bucket bucket-${b.id}`} aria-labelledby={`bk-${b.id}`}>
            <div className="panel-head">
              <div>
                <h2 id={`bk-${b.id}`}>{b.title} <span className="muted small">({list.length})</span></h2>
                <p className="xsmall muted">{b.hint}</p>
              </div>
              {b.id === 'missing' && (
                <span className="cta-stack">
                  <Button size="sm" variant="primary" icon={RefreshCw} loading={run.isPending} cost={rerun} costNote={false} onClick={recheck}>Re-check</Button>
                  <CostNote cost={rerun} />
                </span>
              )}
            </div>
            {body}
          </section>
        );
      })}

      <p className="xsmall faint">
        This check reads the full tender and your company papers. Page references are shown only where we found the quoted text on that page.
        Confirm the final decision against the tender document before you bid.
      </p>
    </div>
  );
}

function ReqRow({ item, bucket }) {
  const [open, setOpen] = useState(false);
  const req = item.requirement || {};
  const r = RESULT[item.status] || RESULT.UNVERIFIED;
  const [to, cta] = companySection(req.category);
  const q = item.pre_bid_query_draft;
  const gap = shortfallInr(item);
  const dq = isDisqualifier(item);
  const evidence = Array.isArray(item.evidence) ? item.evidence : [];
  const cite = { page: req.page_number, clause: req.clause_ref, snippet: req.exact_snippet, status: req.citation_status };

  const have = bucket === 'met' && evidence.length
    ? evidence[0].label
    : item.company_value_display || <span className="faint">Not in your papers</span>;

  return (
    <div className={`req-row ${dq ? 'req-dq' : ''}`}>
      <button type="button" className="req-btn" aria-expanded={open} onClick={() => setOpen(!open)}>
        <span>
          <span className="req-title">{req.title || 'Requirement'}</span>
          {!req.is_mandatory && <span className="xsmall faint"> · optional</span>}
        </span>
        <span className="req-col">{required(req)}</span>
        <span className="req-col">
          {have}
          {gap != null && <span className="shortfall">Short by {formatINRShort(gap)}</span>}
        </span>
        <span><Badge tone={r.tone} icon={r.icon}>{dq ? 'Disqualifier' : r.label}</Badge></span>
        <ChevronDown aria-hidden="true" />
      </button>

      {bucket === 'missing' && (
        <div className="req-inline">
          <Button as={Link} to={to} size="sm" icon={Upload}>{cta}</Button>
          <CitationChip {...cite} />
        </div>
      )}

      {open && (
        <div className="req-detail">
          <div className="row-between">
            <span className="xsmall faint">{req.category}</span>
            {bucket !== 'missing' && <CitationChip {...cite} />}
          </div>
          {bucket === 'met' && evidence.length > 0 && (
            <div className="stack-sm">
              <p className="strong">Met by</p>
              <ul className="evidence">{evidence.map((e) => <li key={e.label}><Check aria-hidden="true" />{e.label}</li>)}</ul>
            </div>
          )}
          {item.rationale && <p><span className="strong">Why: </span>{item.rationale}</p>}
          {(bucket === 'gap' || bucket === 'missing' || bucket === 'check') && (
            <div className="fix stack-sm">
              <p className="strong">{bucket === 'check' ? 'What to do' : 'How to fix'}</p>
              {bucket === 'missing' && <p>Add the matching detail or document to your company papers, then re-check. Re-checking is free.</p>}
              {bucket === 'gap' && <p>If you have a document that meets this, add it and re-check. If not, consider a joint venture partner who meets it, or ask the department to relax it in the pre-bid meeting.</p>}
              {bucket === 'check' && <p>Open the clause and decide yourself. If your papers cover it, add them so the next check can confirm it.</p>}
              {bucket !== 'missing' && (
                <div className="row">
                  <Button as={Link} to={to} size="sm">{cta}</Button>
                </div>
              )}
              {q && (
                <details>
                  <summary className="small strong">Draft pre-bid question</summary>
                  <div className="small stack-sm mt-3">
                    <p><span className="muted">Clause:</span> {q.clause_ref}</p>
                    <p><span className="muted">Current:</span> {q.existing_provision}</p>
                    <p><span className="muted">Request:</span> {q.requested_relaxation}</p>
                    <p><span className="muted">Reason:</span> {q.justification}</p>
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
