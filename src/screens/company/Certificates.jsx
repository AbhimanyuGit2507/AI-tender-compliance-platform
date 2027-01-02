import { useState } from 'react';
import { Plus, Trash2 } from 'lucide-react';
import { Badge, Button, Dialog, Field, IconButton, Notice, useToast } from '../../ui';
import { useAddCertificate, useDeleteCertificate } from '../../data/verdict';
import { useCan } from '../../data/platform';
import { closingInfo, formatDate } from '../../lib/format';
import { tx } from '../../lib/i18n';

const EMPTY = { name: '', valid_until: '' };

/** Licences and certificates the eligibility check matches by name, class and authority. */
export function Certificates({ list }) {
  const [form, setForm] = useState(null);
  const [error, setError] = useState(null);
  const add = useAddCertificate();
  const can = useCan();
  const [deleting, setDeleting] = useState(null);
  const { toast } = useToast();

  const onSubmit = async (e) => {
    e.preventDefault();
    if (form.name.trim().length < 3) {
      setError(tx('Enter the name as printed on the certificate.'));
      return;
    }
    setError(null);
    try {
      await add.mutateAsync({ name: form.name.trim(), valid_until: form.valid_until || null });
      setForm(null);
      toast(tx('Added'));
    } catch {
      // Shown below.
    }
  };

  return (
    <section className="panel" aria-labelledby="co-certs">
      <div className="panel-head">
        <h2 id="co-certs">{tx('Licences and certificates we check')}</h2>
        {!form && can.edit && <Button size="sm" icon={Plus} onClick={() => setForm(EMPTY)}>{tx('Add one')}</Button>}
      </div>
      {list.length === 0 && !form && (
        <p className="panel-body small faint">
          {tx('Add your contractor registration, ISO, electrical licence, EPF and ESIC. Write the class and the authority too, like “PWD Maharashtra Class 1-A”.')}
        </p>
      )}
      {list.length > 0 && (
        <ul className="ledger co-doclist">
          {list.map((c) => {
            const expired = c.expiry_date && closingInfo(c.expiry_date).tone === 'closed';
            return (
              <li key={c.id} className="co-certrow">
                <div className="grow">
                  <span className="strong small co-file-name">{c.name}</span>
                  <span className="xsmall faint co-role">{c.expiry_date ? tx('Valid till {date}', { date: formatDate(c.expiry_date) }) : tx('No expiry date saved')}</span>
                </div>
                {expired && <Badge tone="fail">{tx('Expired')}</Badge>}
                {can.manage && <IconButton label={tx('Remove {name}', { name: c.name })} icon={Trash2} onClick={() => setDeleting(c)} />}
              </li>
            );
          })}
        </ul>
      )}
      {form && (
        <form className="panel-body stack" onSubmit={onSubmit} noValidate>
          <div className="co-grid">
            <Field label={tx('Name, class and authority')} error={error} hint={tx('e.g. {example}', { example: 'PWD Maharashtra Class 1-A' })}>
              {(p) => <input className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} {...p} />}
            </Field>
            <Field label={tx('Valid till')} hint={tx('Leave empty if it does not expire, like GST or PAN.')}>
              {(p) => <input type="date" className="input" value={form.valid_until} onChange={(e) => setForm({ ...form, valid_until: e.target.value })} {...p} />}
            </Field>
          </div>
          <div className="row">
            <Button type="submit" variant="primary" loading={add.isPending}>{tx('Add')}</Button>
            <Button variant="ghost" onClick={() => { setForm(null); setError(null); }}>{tx('Cancel')}</Button>
          </div>
        </form>
      )}
      {add.isError && <Notice tone="fail">{tx('That didn’t work: {reason} Try again.', { reason: add.error?.message })}</Notice>}
      {deleting && <RemoveDialog cert={deleting} onClose={() => setDeleting(null)} />}
    </section>
  );
}

function RemoveDialog({ cert, onClose }) {
  const del = useDeleteCertificate();
  const { toast } = useToast();
  return (
    <Dialog
      open
      onClose={onClose}
      title={tx('Remove this certificate?')}
      description={cert.name}
      footer={(
        <>
          <Button variant="ghost" onClick={onClose}>{tx('Keep it')}</Button>
          <Button variant="danger" loading={del.isPending} onClick={() => del.mutate(cert.id, { onSuccess: () => { toast(tx('Removed')); onClose(); } })}>{tx('Remove')}</Button>
        </>
      )}
    >
      {del.isError
        ? <Notice tone="fail">{tx('That didn’t work: {reason} Try again.', { reason: del.error?.message })}</Notice>
        : <p className="small muted">{tx('Eligibility checks will stop counting it. The uploaded file, if there is one, stays under Documents.')}</p>}
    </Dialog>
  );
}
