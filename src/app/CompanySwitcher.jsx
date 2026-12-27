import { useState } from 'react';
import { Building2, LayoutGrid, Plus } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Button, Dialog, Field, MenuItem, Notice, useToast } from '../ui';
import { useAddCompany, useSwitchCompany, useWorkspaces } from '../data/platform';
import { tx, txCredits } from '../lib/i18n';
import '../screens/platform.css';

// Nobody is made to give a name at sign-up.
const nameOf = (company) => company.name || tx('Company without a name');

/** The company being worked on, shown only to people who have more than one. */
export function CurrentCompany() {
  const companies = useWorkspaces().data || [];
  const current = companies.find((c) => c.is_current);
  if (companies.length < 2 || !current) return null;
  return <span className="current-company small" title={nameOf(current)}><Building2 aria-hidden="true" /><span>{nameOf(current)}</span></span>;
}

/** Account-menu items: the companies this person works in. */
export function CompanyMenuItems({ onAdd }) {
  const companies = useWorkspaces().data || [];
  const change = useSwitchCompany();
  const { toast } = useToast();
  return (
    <>
      <div className="menu-sep" />
      <div className="menu-label">{tx('Company')}</div>
      {companies.map((c) => (
        <MenuItem
          key={c.tenant_id}
          icon={Building2}
          aria-checked={c.is_current}
          disabled={change.isPending}
          onClick={() => !c.is_current && change.mutate({ tenantId: c.tenant_id }, { onError: (e) => toast(e.message, 'error') })}
        >
          <span className="menu-ellipsis">{nameOf(c)}</span>
        </MenuItem>
      ))}
      {companies.length > 1 && <MenuItem as={Link} to="/desk" icon={LayoutGrid}>{tx('All companies')}</MenuItem>}
      <MenuItem icon={Plus} onClick={onAdd}>{tx('Add a company')}</MenuItem>
    </>
  );
}

export function AddCompanyDialog({ onClose }) {
  const add = useAddCompany();
  const change = useSwitchCompany();
  const [name, setName] = useState('');
  const error = add.error || change.error;
  const submit = async (e) => {
    e?.preventDefault();
    if (name.trim().length < 2) return;
    try {
      const created = add.data || (await add.mutateAsync(name.trim()));
      await change.mutateAsync({ tenantId: created.tenant_id, path: '/company/details' });
    } catch { /* shown below */ }
  };
  return (
    <Dialog
      open
      onClose={onClose}
      title={tx('Add a company')}
      description={tx('For consultants and groups. Each company has its own tenders, papers and credits.')}
      footer={(
        <>
          <Button variant="ghost" onClick={onClose}>{tx('Cancel')}</Button>
          <Button variant="primary" disabled={name.trim().length < 2} loading={add.isPending || change.isPending} onClick={submit}>{tx('Add and open')}</Button>
        </>
      )}
    >
      <form className="stack" onSubmit={submit}>
        <Field label={tx('Company name')}>
          {(p) => <input className="input" maxLength={255} value={name} onChange={(e) => setName(e.target.value)} {...p} />}
        </Field>
        <p className="small muted">
          {tx('It starts with {count}. Move bought credits to it from Billing. The free daily read is shared by all your companies.', { count: txCredits(0) })}
        </p>
        {error && <Notice tone="fail">{error.message}</Notice>}
      </form>
    </Dialog>
  );
}
