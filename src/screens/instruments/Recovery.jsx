import { useState } from 'react';
import { FileDown, History } from 'lucide-react';
import { Badge, Button, ErrorState, Notice, Sheet, SkeletonList, useToast } from '../../ui';
import { useInstrumentTimeline, useMakeLetter } from '../../data/platform';
import { statusOf } from '../../data/phase2';
import { formatDate, formatDateTime, formatINR, formatINRShort } from '../../lib/format';
import { tx, txCount } from '../../lib/i18n';
import { kindName, letterName } from './labels';
import '../screens.css';
import '../platform.css';

/** Money that should be back by now, longest wait first, with the next letter to send. */
export function Recovery({ stuck, onOpen, canEdit = true }) {
  const make = useMakeLetter();
  const { toast } = useToast();
  if (!stuck?.count) return null;
  return (
    <section className="panel" aria-labelledby="in-stuck">
      <div className="panel-head">
        <h2 id="in-stuck">{tx('{amount} to get back', { amount: formatINRShort(stuck.total_inr) })}</h2>
        {stuck.overdue_count > 0 && <Badge tone="fail">{tx('{n} past the due date', { n: stuck.overdue_count })}</Badge>}
      </div>
      <div className="panel-body"><ul className="line-list">
        {stuck.items.map((i) => (
          <li key={i.id}>
            <span className="grow">
              <span className="strong">{kindName(i.kind)} {formatINR(i.amount_inr)}</span>
              {i.tender_title && <span className="block small">{i.tender_title}</span>}
              <span className={`block xsmall ${i.overdue ? 'text-fail' : 'muted'}`}>
                {i.days_waiting ? tx('Waiting {days}', { days: txCount(i.days_waiting, 'day') }) : tx('Waiting since today')} · {i.due_on ? tx('due back by {date}', { date: formatDate(i.due_on) }) : tx('refund date not stated in the tender')}
              </span>
            </span>
            <Button size="sm" icon={History} onClick={() => onOpen(i.id)}>{tx('History')}</Button>
            {canEdit && i.next_letter && i.tender_id && (
              <Button size="sm" variant="primary" icon={FileDown} loading={make.isPending && make.variables?.id === i.id} busyLabel={tx('Writing the letter…')}
                onClick={() => make.mutate({ id: i.id, letter: i.next_letter }, {
                  onSuccess: () => toast(tx('Letter downloaded. Fill the marked places, sign and send it.')),
                  onError: (e) => toast(e.message, 'error'),
                })}>
                {letterName(i.next_letter)}
              </Button>
            )}
          </li>
        ))}
      </ul></div>
    </section>
  );
}

function eventText(e) {
  if (e.kind === 'letter') return tx('{letter} made', { letter: letterName(e.detail) || tx('Letter') });
  if (e.kind === 'created') return tx('Recorded as “{status}”', { status: tx(statusOf(e.detail).label) });
  return tx('Moved to “{status}”', { status: tx(statusOf(e.detail).label) });
}

export function HistorySheet({ record, onClose, canEdit = true }) {
  const t = useInstrumentTimeline(record.id);
  const make = useMakeLetter();
  const [error, setError] = useState('');
  const guarantee = ['bg', 'pbg'].includes(record.kind) || record.mode === 'bg';
  const letters = [guarantee ? 'bg_return' : 'first_request', 'reminder', 'escalation'];
  const events = t.data?.events || [];
  const sent = events.filter((e) => e.kind === 'letter').map((e) => e.detail);
  const open = ['active', 'refund_due'].includes(record.status) && record.tender_id;
  return (
    <Sheet open onClose={onClose} title={`${kindName(record.kind)} ${formatINRShort(record.amount_inr) || ''}`}>
      <div className="stack">
        <div className="stack-sm small">
          <span><span className="strong">{tx('Due back:')}</span> {record.refund_due_on ? formatDate(record.refund_due_on) : tx('not stated')}</span>
          {record.refund_rule && <span className="muted">{record.refund_rule}</span>}
        </div>
        {canEdit && open && (
          <div className="stack-sm">
            <h3>{tx('Letters')}</h3>
            <p className="small muted">{tx('Each letter is a Word file on your letterhead. It states only what is recorded here and in the tender.')}</p>
            <div className="row">
              {letters.map((l, n) => (
                <Button key={l} size="sm" icon={FileDown} variant={t.data?.next_letter === l ? 'primary' : 'secondary'}
                  disabled={t.isLoading || (n > 0 && !sent.includes(letters[n - 1]))}
                  loading={make.isPending && make.variables?.letter === l} busyLabel={tx('Writing the letter…')}
                  onClick={() => { setError(''); make.mutate({ id: record.id, letter: l }, { onError: (e) => setError(e.message) }); }}>
                  {letterName(l)}
                </Button>
              ))}
            </div>
            {error && <Notice tone="fail">{error}</Notice>}
          </div>
        )}
        <div className="stack-sm">
          <h3>{tx('History')}</h3>
          {t.isLoading ? <SkeletonList rows={2} h={36} /> : t.isError ? <ErrorState error={t.error} onRetry={t.refetch} /> : events.length === 0 ? (
            <p className="small muted">{tx('No changes recorded yet.')}</p>
          ) : (
            <ul className="line-list">
              {events.map((e) => <li key={e.id}><span className="grow small">{eventText(e)}</span><span className="xsmall muted">{formatDateTime(e.at)}{e.by ? ` · ${e.by}` : ''}</span></li>)}
            </ul>
          )}
        </div>
      </div>
    </Sheet>
  );
}
