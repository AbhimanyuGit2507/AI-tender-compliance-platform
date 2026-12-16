import { useState } from 'react';
import { Mail, MailX, Trash2, Settings2 } from 'lucide-react';
import { Button, Dialog, Field, Notice, useToast } from '../../ui';
import { useDeleteSearch, useSaveSearch, useSavedSearches, useUpdateSearch } from '../../data/phase2';
import { titleCaseSlug } from '../../lib/format';

const KEYS = ['q', 'state', 'category', 'closing', 'value', 'fit'];
const pick = (f) => Object.fromEntries(KEYS.map((k) => [k, f[k] ?? '']));
const same = (a, b) => KEYS.every((k) => String(a?.[k] ?? '') === String(b?.[k] ?? ''));

/** A readable default name, e.g. "Road works · Maharashtra". */
function describe(f) {
  const parts = [];
  if (f.q) parts.push(f.q);
  if (f.category) parts.push(titleCaseSlug(f.category));
  if (f.state) parts.push(titleCaseSlug(f.state));
  if (f.fit === '1') parts.push('likely fit');
  return (parts.join(' · ') || 'All open tenders').slice(0, 80);
}

export function SavedSearches({ current, onApply }) {
  const q = useSavedSearches();
  const [manage, setManage] = useState(false);
  if (q.isError || !q.data?.length) return null;
  return (
    <div className="saved-row" aria-label="Saved searches">
      {q.data.map((s) => (
        <button key={s.id} type="button" className="chip-toggle" aria-pressed={same(s.filters, current)} onClick={() => onApply(s.filters)}>
          {s.name}
          {s.new_count > 0 && <span className="chip-count">{s.new_count} new</span>}
        </button>
      ))}
      <button type="button" className="link-btn small" onClick={() => setManage(true)}><Settings2 aria-hidden="true" />Manage</button>
      {manage && <ManageDialog items={q.data} onClose={() => setManage(false)} />}
    </div>
  );
}

export function SaveSearchDialog({ filters, onClose }) {
  const save = useSaveSearch();
  const { toast } = useToast();
  const [name, setName] = useState(() => describe(filters));
  const [email, setEmail] = useState(true);
  const [error, setError] = useState('');
  const submit = () =>
    save.mutate(
      { name: name.trim() || describe(filters), filters: pick(filters), email_digest: email },
      {
        onSuccess: () => { toast('Search saved'); onClose(); },
        onError: (e) => setError(e.code === 'limit_reached' ? 'You can save up to 10 searches. Delete one first.' : e.message),
      },
    );
  return (
    <Dialog
      open
      onClose={onClose}
      title="Save this search"
      description="Come back to these filters in one click."
      footer={<><Button variant="ghost" onClick={onClose}>Cancel</Button><Button variant="primary" loading={save.isPending} onClick={submit}>Save search</Button></>}
    >
      <div className="stack">
        <Field label="Name">
          {(p) => <input className="input" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} {...p} />}
        </Field>
        <label className="check">
          <input type="checkbox" checked={email} onChange={(e) => setEmail(e.target.checked)} />
          <span>Morning email digest (included with any credit pack)<span className="block xsmall muted">Sent around 7:30 am, only when something new is published.</span></span>
        </label>
        {error && <Notice tone="fail">{error}</Notice>}
      </div>
    </Dialog>
  );
}

function ManageDialog({ items, onClose }) {
  const update = useUpdateSearch();
  const del = useDeleteSearch();
  const { toast } = useToast();
  return (
    <Dialog open onClose={onClose} title="Saved searches" description="Morning email digest (included with any credit pack). Use the envelope to turn it on or off for each search." footer={<Button onClick={onClose}>Done</Button>}>
      <ul className="manage-list">
        {items.map((s) => (
          <li key={s.id}>
            <span className="grow small strong">{s.name}</span>
            <button
              type="button"
              className="icon-btn"
              aria-label={s.email_digest ? `Stop emails for ${s.name}` : `Email new matches for ${s.name}`}
              aria-pressed={s.email_digest}
              title={s.email_digest ? 'Daily email on' : 'Daily email off'}
              onClick={() => update.mutate({ id: s.id, patch: { email_digest: !s.email_digest } }, { onSuccess: () => toast(s.email_digest ? 'Emails stopped' : 'Emails on') })}
            >
              {s.email_digest ? <Mail aria-hidden="true" /> : <MailX aria-hidden="true" />}
            </button>
            <button type="button" className="icon-btn" aria-label={`Delete ${s.name}`}
              onClick={() => del.mutate(s.id, { onSuccess: () => toast('Deleted') })}>
              <Trash2 aria-hidden="true" />
            </button>
          </li>
        ))}
      </ul>
    </Dialog>
  );
}
