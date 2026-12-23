import { useState } from 'react';
import { Check, FileDiff } from 'lucide-react';
import { Badge, Button, EmptyState, ErrorState, Field, Notice, SkeletonList, useToast } from '../../ui';
import { useCorrigenda } from '../../data/hooks';
import { useApplyCorrigendum } from '../../data/verdict';
import { formatDate, parseINR, pluralize } from '../../lib/format';
import { amountError } from '../company/shared';
import { MoneyField } from '../company/MoneyField';
import { AddFilesButton } from './AddFilesButton';
import { CitationChip } from './CitationChip';
import './verdict.css';

const IMPACT = {
  deadline_extension: ['Date changed', 'navy'],
  financial_criteria: ['Money or eligibility changed', 'warn'],
  scope_change: ['Scope changed', 'warn'],
  major: ['Major change', 'fail'],
  minor: ['Minor change', null],
};

/** What the API takes for a typed value; null while it is empty or wrong. */
function typedValue(kind, text) {
  const t = String(text || '').trim();
  if (!t) return null;
  if (kind === 'money') return amountError(t) ? null : parseINR(t);
  if (kind === 'days') return Number(t) > 0 ? Number(t) : null;
  if (kind === 'years') return Number(t) > 0 ? Number(t) / 12 : null;
  return t;
}

function ValueField({ change, value, onChange }) {
  const label = `${change.field_label}, new value`;
  if (change.field_kind === 'money') return <MoneyField label={label} value={value} onChange={onChange} error={amountError(value) || undefined} />;
  const date = change.field_kind === 'date';
  return (
    <Field label={change.field_kind === 'years' ? `${label} (months)` : change.field_kind === 'days' ? `${label} (days)` : label} hint="Copy it from the corrigendum.">
      {(p) => (
        <input
          className="input"
          type={date ? (change.field_key === 'closing_at' ? 'datetime-local' : 'date') : 'number'}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          {...p}
        />
      )}
    </Field>
  );
}

function after(res) {
  const parts = [res.applied ? `${pluralize(res.applied, 'change')} accepted.` : 'Dismissed.'];
  if (res.verdict_after) parts.push(res.verdict_after === res.verdict_before ? 'Eligibility checked again: same result.' : 'Eligibility checked again: the result changed.');
  if (res.bid_file_stale) parts.push('Make your bid file again before you submit.');
  return parts.join(' ');
}

function Change({ c, tenderId, onDone }) {
  const [typed, setTyped] = useState('');
  const apply = useApplyCorrigendum(tenderId);
  const { toast } = useToast();
  const [label, tone] = IMPACT[c.impact_type] || IMPACT.minor;
  const value = c.needs_value ? typedValue(c.field_kind, typed) : null;
  const pending = c.status === 'pending';
  const send = (body) => apply.mutate(body, { onSuccess: (res) => { toast('Saved'); onDone(after(res)); } });

  return (
    <article className="panel-body stack-sm">
      <div className="row-between">
        <span className="strong">{c.field_name}</span>
        <span className="row">
          <Badge tone={tone}>{label}</Badge>
          {c.status === 'applied' && <Badge tone="pass" icon={Check}>Accepted</Badge>}
          {c.status === 'dismissed' && <Badge>Dismissed</Badge>}
          <span className="xsmall faint">{formatDate(c.created_at)}</span>
        </span>
      </div>
      {c.impact_summary && <p className="small">{c.impact_summary}</p>}
      <div className="small diff">
        {c.field_label ? (
          <>
            <p><span className="muted">{c.field_label} was: </span><del>{c.old_display}</del></p>
            {c.new_display && <p><span className="muted">Now: </span><ins>{c.new_display}</ins></p>}
          </>
        ) : (
          <p><span className="muted">Was: </span><del>{c.original_text || 'Not stated'}</del></p>
        )}
        <p><span className="muted">{c.removes_condition ? 'Condition removed: ' : 'Corrigendum says: '}</span><ins>{c.updated_text || 'Not stated'}</ins></p>
      </div>
      <CitationChip page={c.page_number} snippet={c.updated_text} status={c.citation_status} />
      {pending && (
        <>
          {c.needs_value && <div className="vd-change-value"><ValueField change={c} value={typed} onChange={setTyped} /></div>}
          <div className="row">
            <Button
              size="sm"
              variant="primary"
              icon={Check}
              loading={apply.isPending}
              disabled={c.needs_value && value == null}
              onClick={() => send({ change_ids: [c.id], values: value == null ? {} : { [c.id]: value } })}
            >
              Accept
            </Button>
            <Button size="sm" variant="ghost" disabled={apply.isPending} onClick={() => send({ dismiss: [c.id] })}>Dismiss</Button>
          </div>
          {apply.isError && <Notice tone="fail">{apply.error.message}</Notice>}
        </>
      )}
    </article>
  );
}

export function ChangesTab({ t }) {
  const changes = useCorrigenda(t.id);
  const all = useApplyCorrigendum(t.id);
  const [result, setResult] = useState(null);
  const upload = <AddFilesButton tenderId={t.id} unlocked={t.unlocked} category="corrigendum" accept=".pdf,.docx" label="Upload corrigendum" variant="primary" />;

  if (changes.isLoading) return <SkeletonList rows={3} />;
  if (changes.isError) return <ErrorState error={changes.error} onRetry={changes.refetch} />;
  const list = changes.data || [];

  if (!list.length) {
    return (
      <EmptyState icon={FileDiff} title="No changes yet" actions={upload}>
        When the department issues a corrigendum or addendum, upload it here. We show what changed. Once you accept a change, the tender is updated and your eligibility is checked again.
      </EmptyState>
    );
  }

  const waiting = list.filter((c) => c.status === 'pending');
  const ready = waiting.filter((c) => !c.needs_value);
  return (
    <div className="stack">
      <div className="row-between">
        <p className="muted">
          {pluralize(list.length, 'change')} from corrigenda{waiting.length ? `, ${waiting.length} waiting for you` : ''}.
        </p>
        {upload}
      </div>
      {result && <Notice>{result}</Notice>}
      {waiting.length > 0 && (
        <Notice
          tone="warn"
          action={ready.length > 1 && (
            <Button
              size="sm"
              loading={all.isPending}
              onClick={() => all.mutate({ change_ids: ready.map((c) => c.id) }, { onSuccess: (res) => setResult(after(res)) })}
            >
              Accept {ready.length} changes
            </Button>
          )}
        >
          Read each change and accept it. Until then the tender keeps the old dates, amounts and conditions.
        </Notice>
      )}
      {all.isError && <Notice tone="fail">{all.error.message}</Notice>}
      <section className="panel ledger">
        {list.map((c) => <Change key={c.id} c={c} tenderId={t.id} onDone={setResult} />)}
      </section>
    </div>
  );
}
