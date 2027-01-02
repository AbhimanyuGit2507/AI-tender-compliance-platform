import { useState } from 'react';
import { Link } from 'react-router-dom';
import { AlertTriangle, BadgeCheck, Check, CircleHelp, X } from 'lucide-react';
import { Badge, Button, Notice, Term, VerdictStamp, useToast } from '../../ui';
import { useAnswerCondition, useWhatIf } from '../../data/verdict';
import { useCan } from '../../data/platform';
import { formatDate, formatINR, parseINR } from '../../lib/format';
import { quickTogether } from '../../lib/verdict';
import { amountError } from '../company/shared';
import { MoneyField } from '../company/MoneyField';
import { useTr } from '../../data/localized';
import { CitationChip } from './CitationChip';
import { msg, tx, txCount } from '../../lib/i18n';
import './verdict.css';

const TONE = { bad: X, warn: AlertTriangle, good: Check };
const CONFIDENCE = { high: ['pass', msg('Whole tender read')], medium: ['warn', msg('Some checks incomplete')], low: ['warn', msg('Not fully read')] };
const STATUS = {
  NON_COMPLIANT: ['fail', msg('Falls short')],
  MISSING: ['warn', msg('Not in your papers')],
};

function closing(d) {
  if (d.days_left == null) return tx('Closing date not found');
  if (d.days_left < 0) return tx('Closed on {closing_on}', { closing_on: formatDate(d.closing_on) });
  if (d.days_left === 0) return tx('Closes today');
  return tx('{count} left, closes {closing_on}', { count: txCount(d.days_left, 'day'), closing_on: formatDate(d.closing_on) });
}

/** Go / no-go: the answer, the three reasons that matter, the money and how sure we are. */
export function Decision({ verdict, decision: d, fee, actions }) {
  const tr = useTr();
  const [tone, label] = CONFIDENCE[d.confidence.level] || CONFIDENCE.low;
  const m = d.money;
  return (
    <section className="panel panel-pad elig-summary" aria-label={tx('Decision')}>
      <VerdictStamp verdict={verdict} land />
      <div className="stack-sm">
        <h2>{tr(d.headline)}</h2>
        <ul className="vd-reasons">
          {d.reasons.map((r) => {
            const Icon = TONE[r.tone] || AlertTriangle;
            return <li key={r.text} className={`vd-${r.tone}`}><Icon aria-hidden="true" /><span>{tr(r.text)}</span></li>;
          })}
        </ul>
        <div className="counts" aria-label={tx('Summary')}>
          <span>{tx('{met} of {total} must-have conditions met', { met: <b>{d.met_count}</b>, total: <b>{d.total_count}</b> })}</span>
          {d.failed_count > 0 && <span>{tx('{n} you fall short on', { n: <b>{d.failed_count}</b> })}</span>}
          {d.open_count > 0 && <span>{tx('{n} not settled', { n: <b>{d.open_count}</b> })}</span>}
          {d.self_confirmed_count > 0 && <span>{tx('{n} met on your word', { n: <b>{d.self_confirmed_count}</b> })}</span>}
        </div>
        <dl className="vd-money">
          <div><dt>{tx('Time')}</dt><dd>{closing(d)}</dd></div>
          <div>
            <dt><Term k="emd">{tx('EMD')}</Term></dt>
            <dd>
              {m.emd_inr == null ? tx('Not found') : m.emd_exempt ? tx('Exempt ({emd_inr})', { emd_inr: formatINR(m.emd_inr) }) : formatINR(m.emd_inr)}
              {m.emd_maybe_exempt && <span className="xsmall faint co-line">{tx('You may be exempt. See the EMD condition.')}</span>}
            </dd>
          </div>
          <div><dt>{tx('Tender fee')}</dt><dd>{m.tender_fee_inr == null ? fee || tx('Not found') : formatINR(m.tender_fee_inr)}</dd></div>
          {m.performance_security_inr != null && (
            <div><dt>{tx('{security}, if you win', { security: <Term k="pbg">{tx('Performance security')}</Term> })}</dt><dd>{tx('About {performance_security_inr}', { performance_security_inr: formatINR(m.performance_security_inr) })}</dd></div>
          )}
        </dl>
        <p className="xsmall muted vd-confidence">
          <Badge tone={tone} icon={d.confidence.level === 'high' ? BadgeCheck : CircleHelp}>{tx(label)}</Badge>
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
  const can = useCan();
  const { toast } = useToast();
  const send = (value) => save.mutate({ requirementId, answer: value }, { onSuccess: () => toast(tx('Saved')) });
  if (!can.edit) return answer ? <p className="xsmall muted">{tx('You said:')} {answer === 'meets' ? tx('we meet this') : tx('we don’t meet this')}.</p> : null;
  return (
    <div className="stack-sm">
      <div className="row">
        {answer ? (
          <>
            <span className="xsmall muted">{tx('You said:')} {answer === 'meets' ? tx('we meet this') : tx('we don’t meet this')}.</span>
            <Button size="sm" variant="ghost" loading={save.isPending} onClick={() => send('clear')}>{tx('Undo')}</Button>
          </>
        ) : (
          <>
            <Button size="sm" icon={Check} loading={save.isPending} onClick={() => send('meets')}>{tx('We meet this')}</Button>
            <Button size="sm" variant="ghost" disabled={save.isPending} onClick={() => send('does_not_meet')}>{tx('We don’t')}</Button>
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
      <p className="xsmall muted">{tx('The tender says')}{marked ? tx('. Check the marked words') : ''}:</p>
      <blockquote className="vd-clause small">
        {parts.map((x, i) => (i % 2 ? <mark key={i}>{x}</mark> : x))}
      </blockquote>
    </div>
  );
}

const ROLE = {
  proof: msg('These words look like they are about the proof to attach.'),
  same_condition: msg('These words look like part of the same condition.'),
  extra_condition: msg('These words look like a further condition.'),
  relief: msg('These words look like they make the condition easier for some bidders.'),
};

/** What the AI made of the marked words. It explains; the answer stays with the user. */
export function ClauseReading({ reading }) {
  const tr = useTr();
  if (!reading?.check) return null;
  return (
    <div className="vd-reading small stack-sm" role="note">
      <p className="xsmall muted vd-reading-label"><CircleHelp aria-hidden="true" />{tx('AI reading. It can be wrong, so read the clause before you answer.')}</p>
      <p>{ROLE[reading.role] && <>{tx(ROLE[reading.role])} </>}{tr(reading.check)}</p>
    </div>
  );
}

function PathRow({ p, byKey, tenderId, sectionFor }) {
  const tr = useTr();
  const [tone, label] = STATUS[p.status] || ['warn', tx('You need to check')];
  const [to, cta] = sectionFor(p.kind);
  const c = p.citation || {};
  return (
    <li key={p.requirement_id} className="stack-sm">
      <div className="row-between">
        <span className="strong">{tr(p.title)}</span>
        <Badge tone={tone}>{tx(label)}</Badge>
      </div>
      <dl className="vd-need">
        {p.need && <div><dt>{tx('Tender needs')}</dt><dd>{tr(p.need)}</dd></div>}
        <div>
          <dt>{tx('You have')}</dt>
          <dd>{p.have || tx('Not in your papers')}{p.shortfall?.text && <span className="shortfall">{p.shortfall.text}</span>}</dd>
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
          ? <Button as={Link} to="/company/details" size="sm" variant="primary">{tx('Confirm your details')}</Button>
          : !p.clause_unclear && !(p.unread?.length && p.have) && <Button as={Link} to={to} size="sm">{tx(cta)}</Button>}
        <CitationChip page={c.page} clause={c.clause} snippet={c.snippet} status={c.status} docId={c.doc_id} />
      </div>
      {p.confirmable && <AnswerButtons tenderId={tenderId} requirementId={p.requirement_id} />}
    </li>
  );
}

/** Each condition still in the way, worst first, with what settles it. */
export function PathToEligible({ tenderId, path, routes, sectionFor }) {
  const byKey = Object.fromEntries(routes.map((r) => [r.key, r]));
  const conditions = path.filter((p) => p.group !== 'paper');
  const papers = path.filter((p) => p.group === 'paper');
  const rows = (list) => (
    <ol className="vd-path ledger">
      {quickTogether(list).map((p) => <PathRow key={p.requirement_id} p={p} byKey={byKey} tenderId={tenderId} sectionFor={sectionFor} />)}
    </ol>
  );
  return (
    <>
      {conditions.length > 0 && (
        <section className="panel" aria-labelledby="vd-path">
          <div className="panel-head">
            <div>
              <h2 id="vd-path">{tx('What stands between you and eligible')} <span className="muted small">({conditions.length})</span></h2>
              <p className="xsmall muted">{tx('Settle each one. Updating your papers and checking again is free.')}</p>
            </div>
          </div>
          {rows(conditions)}
        </section>
      )}
      {papers.length > 0 && (
        <details className="panel bucket">
          <summary className="panel-head">
            <div>
              <h2>{tx('Papers to prepare for this bid')} <span className="muted small">({papers.length})</span></h2>
              <p className="xsmall muted">{tx('These do not decide if you qualify. The bid file makes or lists them for you.')}</p>
            </div>
          </summary>
          {rows(papers)}
        </details>
      )}
    </>
  );
}

const FIELDS = [
  ['average_turnover_inr', msg('Average yearly turnover')],
  ['work_value_inr', msg('A similar work worth')],
  ['net_worth_inr', msg('Net worth')],
  ['solvency_inr', msg('Solvency certificate')],
  ['commitments_inr', msg('Works in hand')],
];
const PARTNER = [
  ['partner_turnover_inr', msg('Partner’s average turnover')],
  ['partner_work_value_inr', msg('Partner’s similar work')],
  ['partner_net_worth_inr', msg('Partner’s net worth')],
];
const WORD = {
  COMPLIANT: msg('meets'), EXEMPTION_AVAILABLE: msg('exempt'), NON_COMPLIANT: msg('falls short'), MISSING: msg('not in your papers'), NOT_APPLICABLE: msg('does not apply'),
};
const word = (s) => tx(WORD[s] || 'needs a check');

/** Same rules, on numbers typed here. Nothing is saved. */
export function WhatIf({ tenderId }) {
  const [form, setForm] = useState({});
  const [count, setCount] = useState('1');
  const can = useCan();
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
    <MoneyField key={k} label={tx(label)} value={form[k] || ''} error={errors[k] || undefined} onChange={(v) => setForm((f) => ({ ...f, [k]: v }))} />
  );
  const r = run.data;
  if (!can.edit) return null; // the server works it out only for people who may change things
  return (
    <details className="panel vd-whatif">
      <summary className="panel-head">
        <span>
          <span className="vd-summary">{tx('What if your numbers were different?')}</span>
          <span className="xsmall muted co-line">{tx('Try a bigger work, a new certificate or a partner. Nothing is saved.')}</span>
        </span>
      </summary>
      <form className="panel-body stack" onSubmit={submit} noValidate>
        <div className="vd-grid">
          {FIELDS.slice(0, 2).map(money)}
          <div className="field">
            <label className="field-label" htmlFor="vd-count">{tx('How many such works')}</label>
            <select id="vd-count" className="select" value={count} onChange={(e) => setCount(e.target.value)}>
              {[1, 2, 3, 4, 5].map((n) => <option key={n} value={n}>{n}</option>)}
            </select>
          </div>
          {FIELDS.slice(2).map(money)}
        </div>
        <p className="small strong">{tx('With a joint venture partner')}</p>
        <div className="vd-grid">{PARTNER.map(money)}</div>
        <div className="row">
          <Button type="submit" variant="primary" disabled={!filled.length || bad} loading={run.isPending}>{tx('See the result')}</Button>
          {filled.length > 0 && <Button variant="ghost" onClick={() => { setForm({}); run.reset(); }}>{tx('Clear')}</Button>}
        </div>
        {run.isError && <Notice tone="fail">{run.error.message}</Notice>}
        {r && (
          <div className="stack-sm" role="status">
            <div className="row"><span className="small">{tx('With these numbers:')}</span><VerdictStamp verdict={r.verdict} size="sm" /></div>
            {r.notes.map((n) => <p key={n} className="small muted">{n}</p>)}
            {r.changed.length === 0
              ? <p className="small">{tx('No condition changes with these numbers.')}</p>
              : (
                <ul className="vd-reasons">
                  {r.changed.map((c) => {
                    const good = ['COMPLIANT', 'EXEMPTION_AVAILABLE'].includes(c.after);
                    const Icon = good ? Check : AlertTriangle;
                    return (
                      <li key={c.requirement_id} className={good ? 'vd-good' : 'vd-warn'}>
                        <Icon aria-hidden="true" />
                        <span>{c.title}: {c.before === c.after ? tx('still {word}', { word: word(c.after) }) : `${word(c.before)} → ${word(c.after)}`}{c.shortfall?.text ? `. ${c.shortfall.text}` : ''}</span>
                      </li>
                    );
                  })}
                </ul>
              )}
            {r.still_open.length > 0 && <p className="small muted">{tx('Still in the way:')} {r.still_open.map((s) => s.title).join(', ')}.</p>}
          </div>
        )}
      </form>
    </details>
  );
}
