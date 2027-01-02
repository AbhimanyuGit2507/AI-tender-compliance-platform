import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Building2, Plus } from 'lucide-react';
import { Badge, Button, EmptyState, ErrorState, SkeletonList, VerdictStamp, useToast } from '../ui';
import { AddCompanyDialog } from '../app/CompanySwitcher';
import { useDesk, useSwitchCompany } from '../data/platform';
import { formatDate, formatINRShort } from '../lib/format';
import { tx, txCount, txCredits } from '../lib/i18n';
import { useAuth } from '../context/AuthContext';
import { useTitle } from '../lib/useTitle';
import { kindName } from './instruments/labels';
import { roleName } from './settings/roles';
import './screens.css';
import './platform.css';

const inDays = (n) => (n < 0 ? tx('expired') : n === 0 ? tx('today') : tx('in {days}', { days: txCount(n, 'day') }));
const SHOWN = 5;

export default function Desk() {
  useTitle(tx('All companies'));
  const desk = useDesk();
  const [adding, setAdding] = useState(false);

  if (desk.isLoading) return <div className="page"><SkeletonList rows={4} h={140} /></div>;
  if (desk.isError) return <div className="page"><ErrorState error={desk.error} onRetry={desk.refetch} /></div>;
  const { totals, companies } = desk.data;

  return (
    <div className="page">
      <div className="page-head">
        <div><p>{tx('What needs attention in every company you work in.')}</p></div>
        <Button variant="primary" icon={Plus} onClick={() => setAdding(true)}>{tx('Add a company')}</Button>
      </div>
      <div className="stack">
        <dl className="panel panel-pad totals">
          <div><dt>{tx('Open tenders')}</dt><dd>{totals.open_tenders}</dd></div>
          <div><dt>{tx('Close in 14 days')}</dt><dd>{totals.deadlines_14d}</dd></div>
          <div><dt>{tx('Papers to renew')}</dt><dd>{totals.expiring_documents}</dd></div>
          <div><dt>{tx('EMD not back')}</dt><dd className={totals.emd_stuck_inr ? 'text-warn' : ''}>{formatINRShort(totals.emd_stuck_inr) || '₹0'}</dd></div>
        </dl>
        {companies.map((c) => <Company key={c.tenant_id} c={c} />)}
        {companies.length === 1 && (
          <EmptyState icon={Building2} title={tx('Only one company so far')} actions={<Button onClick={() => setAdding(true)}>{tx('Add a company')}</Button>}>
            {tx('Bidding for clients or a sister concern? Add each company to see all their deadlines, papers and EMD here.')}
          </EmptyState>
        )}
      </div>
      {adding && <AddCompanyDialog onClose={() => setAdding(false)} />}
    </div>
  );
}

function Company({ c }) {
  const { user } = useAuth();
  const current = user?.tenant_id === c.tenant_id;
  const change = useSwitchCompany();
  const { toast } = useToast();
  const go = (path) => change.mutate({ tenantId: c.tenant_id, path }, { onError: (e) => toast(e.message, 'error') });
  // A page belongs to one company: open it directly in the current one, switch first for the others.
  const open = (path, text) => (current
    ? <Link to={path}>{text}</Link>
    : <button type="button" className="link-btn break" disabled={change.isPending} onClick={() => go(path)}>{text}</button>);
  const quiet = !c.deadlines_count && !c.verdicts.length && !c.expiring_documents_count && !c.emd_stuck.count;

  return (
    <section className="panel" aria-label={c.name}>
      <div className="panel-head">
        <div className="row grow">
          <h2 className="break">{c.name}</h2>
          <Badge>{roleName(c.role)}</Badge>
          <span className="small muted">{txCredits(c.credits)} · {tx(c.open_tenders === 1 ? '{n} open tender' : '{n} open tenders', { n: c.open_tenders })}</span>
        </div>
        {current ? <Badge tone="navy">{tx('Open now')}</Badge> : <Button size="sm" loading={change.isPending} onClick={() => go('/today')}>{tx('Open')}</Button>}
      </div>
      <div className="panel-body">
        {quiet ? <p className="small muted">{tx('Nothing needs attention in the next 14 days.')}</p> : (
          <div className="desk-grid">
            <Group title={tx('Closing in 14 days')} total={c.deadlines_count} items={c.deadlines} id="tender_id" render={(t) => (
              <><span className="grow small">{open(`/tenders/${t.tender_id}/overview`, t.title)}</span><span className={`xsmall ${t.days_left <= 3 ? 'text-fail' : 'muted'}`}>{inDays(t.days_left)}</span></>
            )} />
            <Group title={tx('Verdicts')} total={c.verdicts.length} items={c.verdicts} id="tender_id" render={(t) => (
              <><span className="grow small">{open(`/tenders/${t.tender_id}/eligibility`, t.title)}</span><VerdictStamp verdict={t.verdict} size="sm" /></>
            )} />
            <Group title={tx('Papers to renew')} total={c.expiring_documents_count} items={c.expiring_documents} id="document_id" render={(d) => (
              <><span className="grow small">{open('/company/documents', d.name)}</span><span className={`xsmall ${d.days_left < 0 ? 'text-fail' : 'text-warn'}`}>{d.days_left < 0 ? tx('expired {date}', { date: formatDate(d.expires_on) }) : inDays(d.days_left)}</span></>
            )} />
            <Group title={tx('EMD not back: {amount}', { amount: formatINRShort(c.emd_stuck.total_inr) })} total={c.emd_stuck.count} items={c.emd_stuck.items} id="id" render={(i) => (
              <><span className="grow small">{open('/instruments', `${kindName(i.kind)}${i.tender_title ? `, ${i.tender_title}` : ''}`)}</span><span className="xsmall num">{formatINRShort(i.amount_inr)}</span></>
            )} />
          </div>
        )}
      </div>
    </section>
  );
}

function Group({ title, total, items, id, render }) {
  if (!total) return null;
  return (
    <div>
      <h3>{title}</h3>
      <ul className="line-list">{items.slice(0, SHOWN).map((x) => <li key={x[id]}>{render(x)}</li>)}</ul>
      {total > SHOWN && <p className="xsmall faint">{tx('and {n} more', { n: total - SHOWN })}</p>}
    </div>
  );
}
