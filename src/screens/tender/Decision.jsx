import { useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertTriangle, BadgeCheck, Check, CircleHelp, X } from 'lucide-react';
import { Badge, Button, Notice, Term, VerdictStamp, useToast } from '../../ui';
import { useAnswerCondition, useWhatIf } from '../../data/verdict';
import { formatDate, formatINRShort, parseINR, pluralize } from '../../lib/format';
import { quickTogether } from '../../lib/verdict';
import { amountError } from '../company/shared';
import { MoneyField } from '../company/MoneyField';
import { useTr } from '../../data/localized';
import { CitationChip } from './CitationChip';
import './verdict.css';

const TONE = { bad: X, warn: AlertTriangle, good: Check };
const CONFIDENCE = { high: ['pass', 'Whole tender read'], medium: ['warn', 'Some checks incomplete'], low: ['warn', 'Not fully read'] };
const STATUS = {
  NON_COMPLIANT: ['fail', 'Falls short'],
  MISSING: ['warn', 'Not in your papers'],
};

function closing(d) {
  if (d.days_left == null) return 'Closing date not found';
  if (d.days_left < 0) return `Closed on ${formatDate(d.closing_on)}`;
  if (d.days_left === 0) return 'Closes today';
  return `${pluralize(d.days_left, 'day')} left, closes ${formatDate(d.closing_on)}`;
}

/** Go / no-go: the answer, the three reasons that matter, the money and how sure we are. */
export function Decision({ verdict, decision: d, actions }) {
  const tr = useTr();
  const [tone, label] = CONFIDENCE[d.confidence.level] || CONFIDENCE.low;
  const m = d.money;
  return (
    <section className="panel panel-pad elig-summary" aria-label="Decision">
      <VerdictStamp verdict={verdict} land />
      <div className="stack-sm">
        <h2>{tr(d.headline)}</h2>
        <ul className="vd-reasons">
          {d.reasons.map((r) => {
            const Icon = TONE[r.tone] || AlertTriangle;
            return <li key={r.text} className={`vd-${r.tone}`}><Icon aria-hidden="true" /><span>{tr(r.text)}</span></li>;
          })}
        </ul>
        <div className="counts" aria-label="Summary">
          <span><b>{d.met_count}</b> of <b>{d.total_count}</b> must-have conditions met</span>
          {d.failed_count > 0 && <span><b>{d.failed_count}</b> you fall short on</span>}
          {d.open_count > 0 && <span><b>{d.open_count}</b> not settled</span>}
          {d.self_confirmed_count > 0 && <span><b>{d.self_confirmed_count}</b> met on your word</span>}
        </div>
        <dl className="vd-money">
          <div><dt>Time</dt><dd>{closing(d)}</dd></div>
          <div>
            <dt><Term k="emd">EMD</Term></dt>
            <dd>
              {m.emd_inr == null ? 'Not found' : m.emd_exempt ? `Exempt (${formatINRShort(m.emd_inr)})` : formatINRShort(m.emd_inr)}
              {m.emd_maybe_exempt && <span className="xsmall faint co-line">You may be exempt. See the EMD condition.</span>}
            </dd>
          </div>
          <div><dt>Tender fee</dt><dd>{m.tender_fee_inr == null ? 'Not found' : formatINRShort(m.tender_fee_inr)}</dd></div>
          {m.performance_security_inr != null && (
            <div><dt><Term k="pbg">Performance security</Term>, if you win</dt><dd>About {formatINRShort(m.performance_security_inr)}</dd></div>
          )}
        </dl>
        <p className="xsmall muted vd-confidence">
          <Badge tone={tone} icon={d.confidence.level === 'high' ? BadgeCheck : CircleHelp}>{label}</Badge>
          <span>{tr(d.confidence.text)}</span>
        </p>
        {actions}
      </div>
    </section>
  );
}

/** "I have checked this myself": offered only on conditions our papers cannot settle. */
export function AnswerButtons({ tenderId, requirementId, answer }) {
  const save = useAnswerCondition(tenderId);
  const { toast } = useToast();
  const send = (value) => save.mutate({ requirementId, answer: value }, { onSuccess: () => toast('Saved') });
  return (
    <div className="stack-sm">
      <div className="row">
        {answer ? (
          <>
            <span className="xsmall muted">You said: {answer === 'meets' ? 'we meet this' : 'we don’t meet this'}.</span>
            <Button size="sm" variant="ghost" loading={save.isPending} onClick={() => send('clear')}>Undo</Button>
          </>
        ) : (
          <>
            <Button size="sm" icon={Check} loading={save.isPending} onClick={() => send('meets')}>We meet this</Button>
            <Button size="sm" variant="ghost" disabled={save.isPending} onClick={() => send('does_not_meet')}>We don’t</Button>
          </>
        )}
      </div>
      {save.isError && <Notice tone="fail">{save.error.message}</Notice>}
    </div>
  );
}

/** The tender's own words, with the part we could not settle marked, so the user can answer without opening the PDF. */
export function ClauseText({ snippet, unread = [] }) {
  if (!snippet) return null;
  const pieces = unread.map((u) => u.trim()).filter((u) => u.length > 1)
    .map((u) => u.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/\s+/g, '\\s+'));
  const parts = pieces.length ? snippet.split(new RegExp(`(${pieces.join('|')})`, 'i')) : [snippet];
  const marked = parts.length > 1;
  return (
    <div className="stack-sm">
      <p className="xsmall muted">The tender says{marked ? '. Check the marked words' : ''}:</p>
      <blockquote className="vd-clause small">
        {parts.map((x, i) => (i % 2 ? <mark key={i}>{x}</mark> : x))}
      </blockquote>
    </div>
  );
}

const ROLE = {
  proof: 'These words look like they are about the proof to attach.',
  same_condition: 'These words look like part of the same condition.',
  extra_condition: 'These words look like a further condition.',
  relief: 'These words look like they make the condition easier for some bidders.',
};

/** What the AI made of the marked words. It explains; the answer stays with the user. */
export function ClauseReading({ reading }) {
  const tr = useTr();
  if (!reading?.check) return null;
  return (
    <div className="vd-reading small stack-sm" role="note">
      <p className="xsmall muted vd-reading-label"><CircleHelp aria-hidden="true" />AI reading. It can be wrong, so read the clause before you answer.</p>
      <p>{ROLE[reading.role] && <>{ROLE[reading.role]} </>}{tr(reading.check)}</p>
    </div>
  );
}

/** Each condition still in the way, worst first, with what settles it. */
export function PathToEligible({ tenderId, path, routes, sectionFor }) {
  const tr = useTr();
  const byKey = Object.fromEntries(routes.map((r) => [r.key, r]));
  return (
    <section className="panel" aria-labelledby="vd-path">
      <div className="panel-head">
        <div>
          <h2 id="vd-path">What stands between you and eligible <span className="muted small">({path.length})</span></h2>
          <p className="xsmall muted">Settle each one. Updating your papers and checking again is free.</p>
        </div>
      </div>
      <ol className="vd-path ledger">
        {quickTogether(path).map((p) => {
          const [tone, label] = STATUS[p.status] || ['warn', 'You need to check'];
          const [to, cta] = sectionFor(p.kind);
          const c = p.citation || {};
          return (
            <li key={p.requirement_id} className="stack-sm">
              <div className="row-between">
                <span className="strong">{tr(p.title)}</span>
                <Badge tone={tone}>{label}</Badge>
              </div>
              <dl className="vd-need">
                {p.need && <div><dt>Tender needs</dt><dd>{tr(p.need)}</dd></div>}
                <div>
                  <dt>You have</dt>
                  <dd>{p.have || 'Not in your papers'}{p.shortfall?.text && <span className="shortfall">{p.shortfall.text}</span>}</dd>
                </div>
              </dl>
              {p.confirmable && <ClauseText snippet={c.snippet} unread={p.unread} />}
              {p.confirmable && <ClauseReading reading={p.reading} />}
              {p.how_to_fix && <p className="small">{tr(p.how_to_fix)}</p>}
              {p.routes.map((k) => byKey[k] && (
                <p key={k} className="small vd-route">
                  <span className="strong">{tr(byKey[k].title)}: </span>{tr(byKey[k].text)}{' '}
                  {byKey[k].snippet && <CitationChip page={byKey[k].page} clause={byKey[k].clause} snippet={byKey[k].snippet} status={byKey[k].page ? 'verified' : null} />}
                </p>
              ))}
              <div className="row">
                {p.awaiting_confirmation
                  ? <Button as={Link} to="/company/details" size="sm" variant="primary">Confirm your details</Button>
                  : !p.clause_unclear && !(p.unread?.length && p.have) && <Button as={Link} to={to} size="sm">{cta}</Button>}
                <CitationChip page={c.page} clause={c.clause} snippet={c.snippet} status={c.status} />
              </div>
              {p.confirmable && <AnswerButtons tenderId={tenderId} requirementId={p.requirement_id} />}
            </li>
          );
        })}
      </ol>
    </section>
  );
}

const FIELDS = [
  ['average_turnover_inr', 'Average yearly turnover'],
  ['work_value_inr', 'A similar work worth'],
  ['net_worth_inr', 'Net worth'],
  ['solvency_inr', 'Solvency certificate'],
  ['commitments_inr', 'Works in hand'],
];
const PARTNER = [
  ['partner_turnover_inr', 'Partner’s average turnover'],
  ['partner_work_value_inr', 'Partner’s similar work'],
  ['partner_net_worth_inr', 'Partner’s net worth'],
];
const WORD = {
  COMPLIANT: 'meets', EXEMPTION_AVAILABLE: 'exempt', NON_COMPLIANT: 'falls short', MISSING: 'not in your papers', NOT_APPLICABLE: 'does not apply',
};
const word = (s) => WORD[s] || 'needs a check';

/** Same rules, on numbers typed here. Nothing is saved. */
export function WhatIf({ tenderId }) {
  const [form, setForm] = useState({});
  const [count, setCount] = useState('1');
  const run = useWhatIf(tenderId);
  const keys = [...FIELDS, ...PARTNER].map(([k]) => k);
  const errors = Object.fromEntries(keys.map((k) => [k, amountError(form[k])]));
  const filled = keys.filter((k) => String(form[k] || '').trim());
  const bad = filled.some((k) => errors[k]);
  const submit = (e) => {
    e.preventDefault();
    if (!filled.length || bad) return;
    run.mutate({ ...Object.fromEntries(filled.map((k) => [k, parseINR(form[k])])), works_count: Number(count) });
  };
  const money = ([k, label]) => (
    <MoneyField key={k} label={label} value={form[k] || ''} error={errors[k] || undefined} onChange={(v) => setForm((f) => ({ ...f, [k]: v }))} />
  );
  const r = run.data;
  return (
    <details className="panel vd-whatif">
      <summary className="panel-head">
        <span>
          <span className="vd-summary">What if your numbers were different?</span>
          <span className="xsmall muted co-line">Try a bigger work, a new certificate or a partner. Nothing is saved.</span>
        </span>
      </summary>
      <form className="panel-body stack" onSubmit={submit} noValidate>
        <div className="vd-grid">
          {FIELDS.slice(0, 2).map(money)}
          <div className="field">
            <label className="field-label" htmlFor="vd-count">How many such works</label>
            <select id="vd-count" className="select" value={count} onChange={(e) => setCount(e.target.value)}>
              {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </div>
          {FIELDS.slice(2).map(money)}
        </div>
        <p className="small strong">With a joint venture partner</p>
        <div className="vd-grid">{PARTNER.map(money)}</div>
        <div className="row">
          <Button type="submit" variant="primary" disabled={!filled.length || bad} loading={run.isPending}>See the result</Button>
          {filled.length > 0 && <Button variant="ghost" onClick={() => { setForm({}); run.reset(); }}>Clear</Button>}
        </div>
        {run.isError && <Notice tone="fail">{run.error.message}</Notice>}
        {r && (
          <div className="stack-sm" role="status">
            <div className="row"><span className="small">With these numbers:</span><VerdictStamp verdict={r.verdict} size="sm" /></div>
            {r.notes.map((n) => <p key={n} className="small muted">{n}</p>)}
            {r.changed.length === 0
              ? <p className="small">No condition changes with these numbers.</p>
              : (
                <ul className="vd-reasons">
                  {r.changed.map((c) => {
                    const good = ['COMPLIANT', 'EXEMPTION_AVAILABLE'].includes(c.after);
                    const Icon = good ? Check : AlertTriangle;
                    return (
                      <li key={c.requirement_id} className={good ? 'vd-good' : 'vd-warn'}>
                        <Icon aria-hidden="true" />
                        <span>{c.title}: {c.before === c.after ? `still ${word(c.after)}` : `${word(c.before)} → ${word(c.after)}`}{c.shortfall?.text ? `. ${c.shortfall.text}` : ''}</span>
                      </li>
                    );
                  })}
                </ul>
              )}
            {r.still_open.length > 0 && <p className="small muted">Still in the way: {r.still_open.map((s) => s.title).join(', ')}.</p>}
          </div>
        )}
      </form>
    </details>
  );
}
