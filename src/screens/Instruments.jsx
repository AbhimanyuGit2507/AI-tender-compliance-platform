import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Plus, Landmark, MoreHorizontal, Pencil, Trash2, History } from 'lucide-react';
import { Badge, Button, Dialog, EmptyState, ErrorState, Menu, MenuItem, SkeletonList, useToast } from '../ui';
import { INSTRUMENT_MODES, statusOf, useDeleteInstrument, useInstrumentSummary, useInstruments, useUpdateInstrument } from '../data/phase2';
import { closingInfo, formatDate, formatINRShort } from '../lib/format';
import { msg, tx, txCount } from '../lib/i18n';
import { useTitle } from '../lib/useTitle';
import { InstrumentDialog } from './instruments/InstrumentDialog';
import { kindName } from './instruments/labels';
import { HistorySheet, Recovery } from './instruments/Recovery';
import { canEdit, canManage } from '../data/platform';
import { useAuth } from '../context/AuthContext';
import './screens.css';

const FILTERS = [
  ['', msg('All')],
  ['active', msg('With department')],
  ['refund_due', msg('Refund due')],
  ['closed', msg('Closed')],
];
const CLOSED = ['refunded', 'released', 'forfeited'];

export default function Instruments() {
  useTitle(tx('EMD and guarantees'));
  const [filter, setFilter] = useState('');
  const [dialog, setDialog] = useState(null); // {} for new, record for edit
  const [historyId, setHistoryId] = useState(null);
  const { user } = useAuth();
  const editable = canEdit(user);
  const list = useInstruments();
  const summary = useInstrumentSummary();

  const opened = (list.data || []).find((r) => r.id === historyId);
  const rows = (list.data || []).filter((r) => (filter === 'closed' ? CLOSED.includes(r.status) : !filter || r.status === filter));

  return (
    <div className="page">
      <div className="page-head">
        <div>
          <p>{tx('Money you have deposited with departments, and when it should come back.')}</p>
        </div>
        {editable && <Button variant="primary" icon={Plus} onClick={() => setDialog({})}>{tx('Add record')}</Button>}
      </div>

      {list.isLoading ? (
        <SkeletonList rows={4} />
      ) : list.isError ? (
        <ErrorState error={list.error} onRetry={list.refetch} />
      ) : (list.data || []).length === 0 ? (
        <EmptyState
          icon={Landmark}
          title={tx('No EMD or guarantees recorded')}
          actions={editable && <Button variant="primary" icon={Plus} onClick={() => setDialog({})}>{tx('Add your first record')}</Button>}
        >
          {tx('Record each EMD and bank guarantee you give. You will see how much money is locked with departments, get a reminder before a guarantee expires, and know when to ask for a refund. When you mark a tender lost or dropped, its EMD moves to “Refund due” by itself.')}
        </EmptyState>
      ) : (
        <div className="stack">
          {summary.data && (
            <dl className="panel panel-pad record record-wide">
              <div><dt>{tx('Locked with departments')}</dt><dd>{formatINRShort(summary.data.locked_inr) || '₹0'}</dd></div>
              <div><dt>{tx('Refund due')}</dt><dd className={summary.data.refund_due_inr ? 'text-warn' : ''}>{formatINRShort(summary.data.refund_due_inr) || '₹0'}</dd></div>
              <div><dt>{tx('Expiring in 30 days')}</dt><dd>{summary.data.expiring_30d?.length || 0}</dd></div>
            </dl>
          )}

          <Recovery stuck={summary.data?.stuck} canEdit={editable} onOpen={setHistoryId} />

          <div className="filters" role="group" aria-label={tx('Show')}>
            {FILTERS.map(([id, label]) => (
              <button key={id} type="button" className="chip-toggle" aria-pressed={filter === id} onClick={() => setFilter(id)}>{tx(label)}</button>
            ))}
          </div>

          <div className="panel table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">{tx('Type')}</th>
                  <th scope="col">{tx('Tender')}</th>
                  <th scope="col" className="num">{tx('Amount')}</th>
                  <th scope="col">{tx('Paid as')}</th>
                  <th scope="col">{tx('Valid until')}</th>
                  <th scope="col">{tx('Status')}</th>
                  <th scope="col"><span className="visually-hidden">{tx('Actions')}</span></th>
                </tr>
              </thead>
              <tbody>
                {rows.length === 0 && <tr><td colSpan={7} className="muted">{tx('Nothing in this group.')}</td></tr>}
                {rows.map((r) => <Row key={r.id} r={r} editable={editable} canDelete={canManage(user)} onEdit={() => setDialog(r)} onHistory={() => setHistoryId(r.id)} />)}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {opened && <HistorySheet record={opened} canEdit={editable} onClose={() => setHistoryId(null)} />}
      {dialog && <InstrumentDialog open initial={dialog.id ? dialog : null} onClose={() => setDialog(null)} />}
    </div>
  );
}

function Row({ r, editable, canDelete, onEdit, onHistory }) {
  const update = useUpdateInstrument();
  const del = useDeleteInstrument();
  const { toast } = useToast();
  const [confirm, setConfirm] = useState(false);
  const st = statusOf(r.status);
  const exp = r.expires_on ? closingInfo(`${r.expires_on}T23:59:59+05:30`) : null;
  const mode = INSTRUMENT_MODES.find((m) => m.id === r.mode)?.label || r.mode;

  return (
    <tr>
      <td className="strong">{kindName(r.kind)}</td>
      <td>{r.tender_id ? <Link to={`/tenders/${r.tender_id}/overview`}>{r.tender_title || tx('Open tender')}</Link> : <span className="faint">{tx('Not linked')}</span>}</td>
      <td className="num">{r.mode === 'exempt' && !Number(r.amount_inr) ? <span className="faint">{tx('Exempt')}</span> : formatINRShort(r.amount_inr)}</td>
      <td>{tx(mode)}{r.reference_no && <div className="xsmall faint">{r.reference_no}{r.bank ? ` · ${r.bank}` : ''}</div>}</td>
      <td>
        {r.expires_on ? (
          <>
            {formatDate(r.expires_on)}
            {!CLOSED.includes(r.status) && exp && exp.tone !== 'calm' && (
              <div className={`xsmall ${exp.tone === 'closed' ? 'text-fail' : 'text-warn'}`}>{exp.tone === 'closed' ? tx('Expired') : tx('Expires in {days}', { days: txCount(exp.days, 'day') })}</div>
            )}
          </>
        ) : <span className="faint">—</span>}
      </td>
      <td>
        {r.status === 'refund_due' && editable ? (
          <Button size="sm" loading={update.isPending}
            onClick={() => update.mutate({ id: r.id, patch: { status: 'refunded' } }, { onSuccess: () => toast(tx('Marked refunded')), onError: (e) => toast(e.message, 'error') })}>
            {tx('Mark refunded')}
          </Button>
        ) : <Badge tone={st.tone}>{tx(st.label)}</Badge>}
        {r.status === 'refund_due' && r.refund_due_on && <div className="xsmall muted">{tx('Due back by {date}', { date: formatDate(r.refund_due_on) })}</div>}
      </td>
      <td className="num">
        <Menu label={tx('Record actions')} trigger={(p) => <button type="button" className="icon-btn" aria-label={tx('Record actions')} {...p}><MoreHorizontal aria-hidden="true" /></button>}>
          <MenuItem icon={History} onClick={onHistory}>{tx('Letters and history')}</MenuItem>
          {editable && <MenuItem icon={Pencil} onClick={onEdit}>{tx('Edit')}</MenuItem>}
          {canDelete && <MenuItem icon={Trash2} danger onClick={() => setConfirm(true)}>{tx('Delete')}</MenuItem>}
        </Menu>
        <Dialog
          open={confirm}
          onClose={() => setConfirm(false)}
          title={tx('Delete this record?')}
          footer={<>
            <Button variant="ghost" onClick={() => setConfirm(false)}>{tx('Cancel')}</Button>
            <Button variant="danger" loading={del.isPending} onClick={() => del.mutate(r.id, { onSuccess: () => { setConfirm(false); toast(tx('Deleted')); }, onError: (e) => toast(e.message, 'error') })}>{tx('Delete')}</Button>
          </>}
        >
          <p>{tx('This removes the record from BidBharo only. It does not affect the deposit with the department.')}</p>
        </Dialog>
      </td>
    </tr>
  );
}
