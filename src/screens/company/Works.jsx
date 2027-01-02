import { useCallback, useState } from 'react';
import { Briefcase, Pencil, Plus, Trash2 } from 'lucide-react';
import { Button, Dialog, EmptyState, Field, IconButton, Notice, Term, useToast } from '../../ui';
import { useDeleteProject, useSaveProject } from '../../data/company';
import { useCan } from '../../data/platform';
import { formatDate, formatINRShort, parseINR } from '../../lib/format';
import { msg, tx } from '../../lib/i18n';
import { amountError, amountText } from './shared';
import { MoneyField } from './MoneyField';

const CATEGORIES = [
  msg('Buildings'),
  msg('Roads and bridges'),
  msg('Water supply and sewerage'),
  msg('Irrigation'),
  msg('Electrical'),
  msg('Maintenance and repairs'),
  msg('Railways'),
  msg('Supply and installation'),
  msg('Other'),
];

const STATUS = [['completed', msg('Fully completed')], ['substantial', msg('Substantially completed')], ['ongoing', msg('Still going on')]];
const ROLE = [['prime', msg('Main contractor')], ['jv', msg('Joint venture partner')], ['subcontract', msg('Subcontractor')]];

// Nothing is chosen for the user: a wrong date or type here can turn into a wrong eligibility result.
const EMPTY = { name: '', client: '', value: '', completion_date: '', category: '', completion_status: 'completed', role: 'prime', share_pct: '' };

function toForm(p) {
  if (!p) return EMPTY;
  return {
    name: p.name || '',
    client: p.client || '',
    value: amountText(p.value_inr),
    completion_date: p.completion_date || '',
    category: p.category || '',
    completion_status: p.completion_status || 'completed',
    role: p.role || 'prime',
    share_pct: p.share_pct ? String(p.share_pct) : '',
  };
}

function validate(f) {
  const e = {};
  if (f.name.trim().length < 2) e.name = tx('Enter the name of the work as on the work order.');
  if (f.client.trim().length < 2) e.client = tx('Enter the department or client who gave the work.');
  const v = amountError(f.value, { required: true, positive: true });
  if (v) e.value = v;
  const share = Number(f.share_pct);
  if (f.role === 'jv' && f.share_pct && !(share > 0 && share <= 100)) e.share_pct = tx('Enter your share as a number from 1 to 100.');
  if (f.completion_status !== 'ongoing' && f.completion_date && new Date(f.completion_date) > new Date()) {
    e.completion_date = tx('This date is in the future. Choose “Still going on” if the work is not finished.');
  }
  return e;
}

function WorkDialog({ work, onClose }) {
  const [form, setForm] = useState(() => toForm(work));
  const [tried, setTried] = useState(false);
  const save = useSaveProject();
  const { toast } = useToast();
  const errors = validate(form);
  const show = (k) => (tried ? errors[k] : undefined);
  const set = (k) => (e) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const cats = !form.category || CATEGORIES.includes(form.category) ? CATEGORIES : [form.category, ...CATEGORIES];
  const isEdit = Boolean(work);

  const onSubmit = async (e) => {
    e.preventDefault();
    setTried(true);
    if (Object.keys(errors).length) return;
    try {
      await save.mutateAsync({
        id: work?.id,
        data: {
          name: form.name.trim(),
          client: form.client.trim(),
          value_inr: parseINR(form.value),
          completion_date: form.completion_date || null,
          // Keep a year saved earlier until the exact date is added.
          completion_year: form.completion_date ? null : work?.completion_year ?? null,
          completion_status: form.completion_status,
          role: form.role,
          share_pct: form.role === 'jv' && form.share_pct ? Number(form.share_pct) : null,
          category: form.category || null,
        },
      });
      toast(isEdit ? tx('Saved') : tx('Work added'));
      onClose();
    } catch {
      // Shown below from save.error.
    }
  };

  return (
    <Dialog
      open
      onClose={onClose}
      title={isEdit ? tx('Edit completed work') : tx('Add completed work')}
      description={tx('Use the figures from the completion certificate.')}
      footer={(
        <>
          <Button variant="ghost" onClick={onClose}>{tx('Cancel')}</Button>
          <Button variant="primary" type="submit" form="co-work-form" loading={save.isPending}>
            {isEdit ? tx('Save work') : tx('Add work')}
          </Button>
        </>
      )}
    >
      <form id="co-work-form" className="stack" onSubmit={onSubmit} noValidate>
        <Field label={tx('Name of work')} error={show('name')}>
          {(p) => <input className="input" value={form.name} onChange={set('name')} data-autofocus {...p} />}
        </Field>
        <Field label={tx('Client or department')} error={show('client')} hint={tx('e.g. {example}', { example: 'PWD Division 2, Nagpur' })}>
          {(p) => <input className="input" value={form.client} onChange={set('client')} {...p} />}
        </Field>
        <MoneyField
          label={tx('Value of work completed')}
          value={form.value}
          onChange={(v) => setForm((f) => ({ ...f, value: v }))}
          error={show('value')}
          hint={tx('Final executed value, not the tender value.')}
          required
        />
        <div className="co-grid">
          <Field label={tx('Status')}>
            {(p) => (
              <select className="select" value={form.completion_status} onChange={set('completion_status')} {...p}>
                {STATUS.map(([v, l]) => <option key={v} value={v}>{tx(l)}</option>)}
              </select>
            )}
          </Field>
          <Field
            label={tx('Date completed')}
            error={errors.completion_date}
            hint={!form.completion_date && work?.completion_year
              ? tx('Only the year {year} is saved. Add the exact date.', { year: work.completion_year })
              : tx('As on the completion certificate. Tenders count works from the last few years.')}
          >
            {(p) => <input type="date" className="input" value={form.completion_date} onChange={set('completion_date')} disabled={form.completion_status === 'ongoing'} {...p} />}
          </Field>
          <Field label={tx('Your role')}>
            {(p) => (
              <select className="select" value={form.role} onChange={set('role')} {...p}>
                {ROLE.map(([v, l]) => <option key={v} value={v}>{tx(l)}</option>)}
              </select>
            )}
          </Field>
          {form.role === 'jv' && (
            <Field label={tx('Your share (%)')} error={errors.share_pct} hint={tx('Many tenders count only your share of the value.')}>
              {(p) => <input className="input num" inputMode="decimal" value={form.share_pct} onChange={set('share_pct')} {...p} />}
            </Field>
          )}
          <Field label={tx('Type of work')}>
            {(p) => (
              <select className="select" value={form.category} onChange={set('category')} {...p}>
                <option value="">{tx('Choose a type')}</option>
                {cats.map((c) => <option key={c} value={c}>{tx(c)}</option>)}
              </select>
            )}
          </Field>
        </div>
        {save.isError && (
          <Notice tone="fail">
            {tx(isEdit ? 'The work wasn’t saved: {reason} Try again.' : 'The work wasn’t added: {reason} Try again.', { reason: save.error?.message || tx('the server didn’t respond.') })}
          </Notice>
        )}
      </form>
    </Dialog>
  );
}

function DeleteDialog({ work, onClose }) {
  const del = useDeleteProject();
  const { toast } = useToast();
  const onDelete = async () => {
    try {
      await del.mutateAsync(work.id);
      toast(tx('Deleted'));
      onClose();
    } catch {
      // Shown below.
    }
  };
  return (
    <Dialog
      open
      onClose={onClose}
      title={tx('Delete “{name}”?', { name: work.name })}
      description={tx('Eligibility checks will stop counting this work. You can add it again later.')}
      footer={(
        <>
          <Button variant="ghost" onClick={onClose}>{tx('Keep it')}</Button>
          <Button variant="danger" onClick={onDelete} loading={del.isPending}>{tx('Delete work')}</Button>
        </>
      )}
    >
      {del.isError
        ? <Notice tone="fail">{tx('The work wasn’t deleted: {reason} Try again.', { reason: del.error?.message || tx('the server didn’t respond.') })}</Notice>
        : <p className="small muted">{work.client} · {formatINRShort(work.value_inr)} · {when(work)}</p>}
    </Dialog>
  );
}

function when(w) {
  if (w.completion_status === 'ongoing') return tx('Going on');
  if (w.completion_date) return formatDate(w.completion_date);
  return w.completion_year ? String(w.completion_year) : tx('Add the date');
}

export default function Works({ vault }) {
  const works = [...(vault.projects || [])].sort((a, b) => (b.completion_year || 0) - (a.completion_year || 0));
  const [editing, setEditing] = useState(null); // null | 'new' | work
  const [deleting, setDeleting] = useState(null);
  const can = useCan();
  // Stable callbacks: Dialog re-runs its focus trap when onClose changes.
  const closeEdit = useCallback(() => setEditing(null), []);
  const closeDelete = useCallback(() => setDeleting(null), []);

  return (
    <div className="stack">
      <div className="panel">
        <div className="panel-head">
          <h2>{tx('Completed works')}</h2>
          {can.edit && works.length > 0 && <Button icon={Plus} variant="primary" size="sm" onClick={() => setEditing('new')}>{tx('Add work')}</Button>}
        </div>
        {works.length === 0 ? (
          <EmptyState
            icon={Briefcase}
            title={tx('No completed works yet')}
            actions={can.edit && <Button icon={Plus} variant="primary" onClick={() => setEditing('new')}>{tx('Add work')}</Button>}
          >
            {tx('Tenders ask for {similar} you have finished, for example one work of 80% of the tender value. Add your largest completed works first.', { similar: <Term k="similarWork">{tx('similar work')}</Term> })}
          </EmptyState>
        ) : (
          <div className="table-wrap">
            <table className="table co-works">
              <thead>
                <tr>
                  <th scope="col">{tx('Work')}</th>
                  <th scope="col">{tx('Client')}</th>
                  <th scope="col" className="right">{tx('Value')}</th>
                  <th scope="col">{tx('Completed')}</th>
                  <th scope="col">{tx('Type')}</th>
                  <th scope="col"><span className="visually-hidden">{tx('Actions')}</span></th>
                </tr>
              </thead>
              <tbody>
                {works.map((w) => (
                  <tr key={w.id}>
                    <td className="strong" data-label={tx('Work')}>
                      {w.name}
                      {w.role !== 'prime' && w.role && <span className="xsmall faint co-role">{w.role !== 'jv' ? tx('As subcontractor') : w.share_pct ? tx('Joint venture, {share}% share', { share: w.share_pct }) : tx('Joint venture')}</span>}
                    </td>
                    <td data-label={tx('Client')}>{w.client || '—'}</td>
                    <td className="right money nowrap" data-label={tx('Value')}>{formatINRShort(w.value_inr)}</td>
                    <td className="num" data-label={tx('Completed')}>{when(w)}</td>
                    <td data-label={tx('Type')}>{w.category ? tx(w.category) : '—'}</td>
                    <td>
                      <div className="row co-actions">
                        {can.edit && <IconButton label={tx('Edit {name}', { name: w.name })} icon={Pencil} onClick={() => setEditing(w)} />}
                        {can.manage && <IconButton label={tx('Delete {name}', { name: w.name })} icon={Trash2} onClick={() => setDeleting(w)} />}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
      {works.length > 0 && (
        <p className="xsmall faint">
          {tx('Upload the completion certificates under Documents so each work can be proved in the bid.')}
        </p>
      )}
      {editing && <WorkDialog work={editing === 'new' ? null : editing} onClose={closeEdit} />}
      {deleting && <DeleteDialog work={deleting} onClose={closeDelete} />}
    </div>
  );
}
