import { useState } from 'react';
import { Check, FileDiff } from 'lucide-react';
import { Badge, Button, EmptyState, ErrorState, Field, Notice, SkeletonList, useToast } from '../../ui';
import { useCorrigenda } from '../../data/hooks';
import { useApplyCorrigendum } from '../../data/verdict';
import { useCan } from '../../data/platform';
import { formatDate, parseINR } from '../../lib/format';
import { amountError } from '../company/shared';
import { MoneyField } from '../company/MoneyField';
import { AddFilesButton } from './AddFilesButton';
import { CitationChip } from './CitationChip';
import { FileNotes } from './FileNotes';
import { msg, tx, txCount } from '../../lib/i18n';
import './verdict.css';

const IMPACT = {
  deadline_extension: [msg('Date changed'), 'navy'],
  financial_criteria: [msg('Money or eligibility changed'), 'warn'],
  scope_change: [msg('Scope changed'), 'warn'],
  major: [msg('Major change'), 'fail'],
  minor: [msg('Minor change'), null],
};

/** What the API takes for a typed value; null while it is empty or wrong. */
function typedValue(kind, text) {
  const t = String(text || '').trim();
  if (!t) return null;
  if (kind === 'money') return amountError(t) ? null : parseINR(t);
  if (kind === 'percent') return Number(t) > 0 && Number(t) <= 100 ? Number(t) : null;
  if (kind === 'days') return Number(t) > 0 ? Number(t) : null;
  if (kind === 'years') return Number(t) > 0 ? Number(t) / 12 : null;
  return t;
}

function ValueField({ change, value, onChange }) {
  const label = tx('{field_label}, new value', { field_label: change.field_label });
  if (change.field_kind === 'money') return <MoneyField label={label} value={value} onChange={onChange} error={amountError(value) || undefined} />;
  const date = change.field_kind === 'date';
  return (
    <Field label={change.field_kind === 'years' ? tx('{label} (months)', { label }) : change.field_kind === 'days' ? tx('{label} (days)', { label }) : change.field_kind === 'percent' ? `${label} (%)` : label} hint={tx('Copy it from the corrigendum.')}>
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
  const parts = [res.applied ? tx('{count} accepted.', { count: txCount(res.applied, 'change') }) : tx('Dismissed.')];
  if (res.verdict_after) parts.push(res.verdict_after === res.verdict_before ? tx('Eligibility checked again: same result.') : tx('Eligibility checked again: the result changed.'));
  if (res.bid_file_stale) parts.push(tx('Make your bid file again before you submit.'));
  return parts.join(' ');
}

function Change({ c, tenderId, onDone }) {
  const [typed, setTyped] = useState('');
  const apply = useApplyCorrigendum(tenderId);
  const { toast } = useToast();
  const [label, tone] = IMPACT[c.impact_type] || IMPACT.minor;
  const value = c.needs_value ? typedValue(c.field_kind, typed) : null;
  const pending = useCan().edit && c.status === 'pending';
  const send = (body) => apply.mutate(body, { onSuccess: (res) => { toast(tx('Saved')); onDone(after(res)); } });

  return (
    <article className="panel-body stack-sm">
      <div className="row-between">
        <span className="strong">{c.field_name}</span>
        <span className="row">
          <Badge tone={tone}>{tx(label)}</Badge>
          {c.status === 'applied' && <Badge tone="pass" icon={Check}>{tx('Accepted')}</Badge>}
          {c.status === 'dismissed' && <Badge>{tx('Dismissed')}</Badge>}
          <span className="xsmall faint">{formatDate(c.created_at)}</span>
        </span>
      </div>
      {c.impact_summary && <p className="small">{c.impact_summary}</p>}
      <div className="small diff">
        {c.field_label ? (
          <>
            <p><span className="muted">{tx('{field_label} was:', { field_label: c.field_label })} </span><del>{c.old_display}</del></p>
            {c.new_display && <p><span className="muted">{tx('Now:')} </span><ins>{c.new_display}</ins></p>}
          </>
        ) : !c.cancels_tender && (
          <p><span className="muted">{tx('Was:')} </span><del>{c.original_text || tx('Not stated')}</del></p>
        )}
        <p><span className="muted">{c.removes_condition ? tx('Condition removed: ') : tx('Corrigendum says: ')}</span><ins>{c.updated_text || tx('Not stated')}</ins></p>
      </div>
      <CitationChip page={c.page_number} snippet={c.updated_text} status={c.citation_status} docId={c.corrigendum_doc_id} />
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
              {c.cancels_tender ? tx('Mark as cancelled') : tx('Accept')}
            </Button>
            <Button size="sm" variant="ghost" disabled={apply.isPending} onClick={() => send({ dismiss: [c.id] })}>{tx('Dismiss')}</Button>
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
  const can = useCan();
  const [result, setResult] = useState(null);
  const upload = <AddFilesButton tenderId={t.id} unlocked={t.unlocked} category="corrigendum" accept=".pdf,.docx" label={tx('Upload corrigendum')} variant="primary" />;

  const notes = <FileNotes t={t} only={(d) => d.is_corrigendum} />;

  if (changes.isLoading) return <SkeletonList rows={3} />;
  if (changes.isError) return <ErrorState error={changes.error} onRetry={changes.refetch} />;
  const list = changes.data || [];

  if (!list.length) {
    return (
      <div className="stack">
        {notes}
        <EmptyState icon={FileDiff} title={tx('No changes yet')} actions={upload}>
          {tx('When the department issues a corrigendum or addendum, upload it here. We show what changed. Once you accept a change, the tender is updated and your eligibility is checked again.')}
        </EmptyState>
      </div>
    );
  }

  const waiting = list.filter((c) => c.status === 'pending');
  const ready = waiting.filter((c) => !c.needs_value);
  return (
    <div className="stack">
      <div className="row-between">
        <p className="muted">
          {waiting.length ? tx('{count} from corrigenda, {waiting} waiting for you.', { count: txCount(list.length, 'change'), waiting: waiting.length }) : tx('{count} from corrigenda.', { count: txCount(list.length, 'change') })}
        </p>
        {upload}
      </div>
      {notes}
      {result && <Notice>{result}</Notice>}
      {waiting.length > 0 && (
        <Notice
          tone="warn"
          action={can.edit && ready.length > 1 && (
            <Button
              size="sm"
              loading={all.isPending}
              onClick={() => all.mutate({ change_ids: ready.map((c) => c.id) }, { onSuccess: (res) => setResult(after(res)) })}
            >
              {tx('Accept {ready} changes', { ready: ready.length })}
            </Button>
          )}
        >
          {tx('Read each change and accept it. Until then the tender keeps the old dates, amounts and conditions.')}
        </Notice>
      )}
      {all.isError && <Notice tone="fail">{all.error.message}</Notice>}
      <section className="panel ledger">
        {list.map((c) => <Change key={c.id} c={c} tenderId={t.id} onDone={setResult} />)}
      </section>
    </div>
  );
}
