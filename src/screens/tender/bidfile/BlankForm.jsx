import { useState } from 'react';
import { Plus, Trash2 } from 'lucide-react';
import { Button, Field, IconButton, useToast } from '../../../ui';
import { useUpdatePack } from '../../../data/bidpack';
import { tx } from '../../../lib/i18n';

const emptyRow = (columns) => columns.map(() => '');

/** Table blanks: works in hand, machinery and other lists the tender asks for in its own columns. */
function GridInput({ field, value, onChange }) {
  const rows = value.length ? value : [emptyRow(field.columns)];
  const set = (r, c, text) => onChange(rows.map((row, i) => (i === r ? field.columns.map((_, j) => (j === c ? text : row[j] || '')) : row)));
  return (
    <fieldset className="pack-grid">
      <legend className="field-label">{field.label}</legend>
      {rows.map((row, r) => (
        <div key={r} className="pack-grid-row">
          {field.columns.map((name, c) => (
            <label key={name + c} className="field">
              <span className="xsmall muted">{name}</span>
              <input className="input" value={row[c] || ''} onChange={(e) => set(r, c, e.target.value)} />
            </label>
          ))}
          {rows.length > 1 && <IconButton label={tx('Remove row {r}', { r: r + 1 })} icon={Trash2} onClick={() => onChange(rows.filter((_, i) => i !== r))} />}
        </div>
      ))}
      <Button size="sm" variant="ghost" icon={Plus} onClick={() => onChange([...rows, emptyRow(field.columns)])}>{tx('Add row')}</Button>
    </fieldset>
  );
}

/**
 * The facts one paper prints. Blanks come first; "all" also shows what is already filled, so it can be corrected.
 * An answer is used in every paper that needs it.
 */
export function BlankForm({ tenderId, item, all = false, onSaved }) {
  const fields = all ? item.fields : item.fields.filter((f) => f.blank);
  const [draft, setDraft] = useState({});
  const [bad, setBad] = useState(null);
  const save = useUpdatePack(tenderId);
  const { toast } = useToast();
  if (!fields.length) return null;

  const submit = (e) => {
    e.preventDefault();
    setBad(null);
    save.mutate({ answers: draft }, {
      onSuccess: (pack) => {
        setDraft({});
        const left = pack.items.find((x) => x.id === item.id)?.blank_count;
        toast(left ? tx('Saved. {left} still to fill in this paper.', { left }) : tx('Saved. Used in every paper that needs it.'));
        onSaved?.();
      },
      onError: (err) => (err.detail?.key ? setBad(err.detail) : toast(err.message, 'error')),
    });
  };

  return (
    <form className="pack-form" onSubmit={submit}>
      <div className="pack-fields">
        {fields.map((f) => {
          const value = draft[f.key] ?? f.value ?? '';
          const set = (v) => setDraft((d) => ({ ...d, [f.key]: v }));
          if (f.columns) return <GridInput key={f.key} field={f} value={Array.isArray(value) ? value : []} onChange={set} />;
          return (
            <Field key={f.key} label={f.label} hint={f.money ? tx('In rupees, digits only') : f.ctx?.replace(/\s*\[fill[^\]]*(\]|$)/g, '')} error={bad?.key === f.key ? bad.message : null}>
              {(p) => (f.long
                ? <textarea className="textarea" rows={2} value={value} onChange={(e) => set(e.target.value)} {...p} />
                : <input className="input" inputMode={f.money ? 'decimal' : undefined} value={value} onChange={(e) => set(e.target.value)} {...p} />)}
            </Field>
          );
        })}
      </div>
      <Button type="submit" size="sm" variant="primary" loading={save.isPending} disabled={!Object.keys(draft).length}>{tx('Save')}</Button>
    </form>
  );
}
