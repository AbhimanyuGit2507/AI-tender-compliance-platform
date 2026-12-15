import { useCallback, useState } from 'react';
import { Briefcase, Pencil, Plus, Trash2 } from 'lucide-react';
import { Button, Dialog, EmptyState, Field, IconButton, Notice, Term, useToast } from '../../ui';
import { useDeleteProject, useSaveProject } from '../../data/company';
import { formatINRShort, parseINR } from '../../lib/format';
import { amountError, amountText } from './shared';
import { MoneyField } from './MoneyField';

const CATEGORIES = [
  'Buildings',
  'Roads and bridges',
  'Water supply and sewerage',
  'Irrigation',
  'Electrical',
  'Maintenance and repairs',
  'Railways',
  'Supply and installation',
  'Other',
];

const EMPTY = { name: '', client: '', value: '', completion_year: String(new Date().getFullYear()), category: 'Buildings' };

function toForm(p) {
  if (!p) return EMPTY;
  return {
    name: p.name || '',
    client: p.client || '',
    value: amountText(p.value_inr),
    completion_year: String(p.completion_year || new Date().getFullYear()),
    category: p.category || 'Other',
  };
}

function validate(f) {
  const e = {};
  if (f.name.trim().length < 2) e.name = 'Enter the name of the work as on the work order.';
  if (f.client.trim().length < 2) e.client = 'Enter the department or client who gave the work.';
  const v = amountError(f.value, { required: true, positive: true });
  if (v) e.value = v;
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
  const thisYear = new Date().getFullYear();
  const years = Array.from({ length: 26 }, (_, i) => thisYear - i);
  const cats = CATEGORIES.includes(form.category) ? CATEGORIES : [form.category, ...CATEGORIES];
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
          completion_year: Number(form.completion_year),
          category: form.category,
        },
      });
      toast(isEdit ? 'Saved' : 'Work added');
      onClose();
    } catch {
      // Shown below from save.error.
    }
  };

  return (
    <Dialog
      open
      onClose={onClose}
      title={isEdit ? 'Edit completed work' : 'Add completed work'}
      description="Use the figures from the completion certificate."
      footer={(
        <>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" type="submit" form="co-work-form" loading={save.isPending}>
            {isEdit ? 'Save work' : 'Add work'}
          </Button>
        </>
      )}
    >
      <form id="co-work-form" className="stack" onSubmit={onSubmit} noValidate>
        <Field label="Name of work" error={show('name')}>
          {(p) => <input className="input" value={form.name} onChange={set('name')} data-autofocus {...p} />}
        </Field>
        <Field label="Client or department" error={show('client')} hint="e.g. PWD Division 2, Nagpur">
          {(p) => <input className="input" value={form.client} onChange={set('client')} {...p} />}
        </Field>
        <MoneyField
          label="Value of work completed"
          value={form.value}
          onChange={(v) => setForm((f) => ({ ...f, value: v }))}
          error={show('value')}
          hint="Final executed value, not the tender value."
          required
        />
        <div className="co-grid">
          <Field label="Year completed">
            {(p) => (
              <select className="select" value={form.completion_year} onChange={set('completion_year')} {...p}>
                {years.map((y) => <option key={y} value={y}>{y}</option>)}
              </select>
            )}
          </Field>
          <Field label="Type of work">
            {(p) => (
              <select className="select" value={form.category} onChange={set('category')} {...p}>
                {cats.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
            )}
          </Field>
        </div>
        {save.isError && (
          <Notice tone="fail">
            {isEdit ? 'The work wasn’t saved' : 'The work wasn’t added'}: {save.error?.message || 'the server didn’t respond.'} Try again.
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
      toast('Deleted');
      onClose();
    } catch {
      // Shown below.
    }
  };
  return (
    <Dialog
      open
      onClose={onClose}
      title={`Delete “${work.name}”?`}
      description="Eligibility checks will stop counting this work. You can add it again later."
      footer={(
        <>
          <Button variant="ghost" onClick={onClose}>Keep it</Button>
          <Button variant="danger" onClick={onDelete} loading={del.isPending}>Delete work</Button>
        </>
      )}
    >
      {del.isError
        ? <Notice tone="fail">The work wasn’t deleted: {del.error?.message || 'the server didn’t respond.'} Try again.</Notice>
        : <p className="small muted">{work.client} · {formatINRShort(work.value_inr)} · {work.completion_year}</p>}
    </Dialog>
  );
}

export default function Works({ vault }) {
  const works = [...(vault.projects || [])].sort((a, b) => (b.completion_year || 0) - (a.completion_year || 0));
  const [editing, setEditing] = useState(null); // null | 'new' | work
  const [deleting, setDeleting] = useState(null);
  // Stable callbacks: Dialog re-runs its focus trap when onClose changes.
  const closeEdit = useCallback(() => setEditing(null), []);
  const closeDelete = useCallback(() => setDeleting(null), []);

  return (
    <div className="stack">
      <div className="panel">
        <div className="panel-head">
          <h2>Completed works</h2>
          {works.length > 0 && <Button icon={Plus} variant="primary" size="sm" onClick={() => setEditing('new')}>Add work</Button>}
        </div>
        {works.length === 0 ? (
          <EmptyState
            icon={Briefcase}
            title="No completed works yet"
            actions={<Button icon={Plus} variant="primary" onClick={() => setEditing('new')}>Add work</Button>}
          >
            Tenders ask for <Term k="similarWork">similar work</Term> you have finished, for example one work of 80% of the
            tender value. Add your largest completed works first.
          </EmptyState>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Work</th>
                  <th scope="col">Client</th>
                  <th scope="col" className="right">Value</th>
                  <th scope="col">Completed</th>
                  <th scope="col">Type</th>
                  <th scope="col"><span className="visually-hidden">Actions</span></th>
                </tr>
              </thead>
              <tbody>
                {works.map((w) => (
                  <tr key={w.id}>
                    <td className="strong">{w.name}</td>
                    <td>{w.client}</td>
                    <td className="right money nowrap">{formatINRShort(w.value_inr)}</td>
                    <td className="num">{w.completion_year}</td>
                    <td>{w.category}</td>
                    <td>
                      <div className="row co-actions">
                        <IconButton label={`Edit ${w.name}`} icon={Pencil} onClick={() => setEditing(w)} />
                        <IconButton label={`Delete ${w.name}`} icon={Trash2} onClick={() => setDeleting(w)} />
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
          Upload the completion certificates under Documents so each work can be proved in the bid.
        </p>
      )}
      {editing && <WorkDialog work={editing === 'new' ? null : editing} onClose={closeEdit} />}
      {deleting && <DeleteDialog work={deleting} onClose={closeDelete} />}
    </div>
  );
}
