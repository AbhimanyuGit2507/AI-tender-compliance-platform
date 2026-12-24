import { useState } from 'react';
import { FileDown, History } from 'lucide-react';
import { Badge, Button, ErrorState, Notice, Sheet, SkeletonList, useToast } from '../../ui';
import { LETTER, useInstrumentTimeline, useMakeLetter } from '../../data/platform';
import { kindLabel, statusOf } from '../../data/phase2';
import { formatDate, formatDateTime, formatINR, formatINRShort, pluralize } from '../../lib/format';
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
        <h2 id="in-stuck">{formatINRShort(stuck.total_inr)} to get back</h2>
        {stuck.overdue_count > 0 && <Badge tone="fail">{stuck.overdue_count} past the due date</Badge>}
      </div>
      <div className="panel-body"><ul className="line-list">
        {stuck.items.map((i) => (
          <li key={i.id}>
            <span className="grow">
              <span className="strong">{kindLabel(i.kind)} {formatINR(i.amount_inr)}</span>
              {i.tender_title && <span className="block small">{i.tender_title}</span>}
              <span className={`block xsmall ${i.overdue ? 'text-fail' : 'muted'}`}>
                {i.days_waiting ? `Waiting ${pluralize(i.days_waiting, 'day')}` : 'Waiting since today'} · {i.due_on ? `due back by ${formatDate(i.due_on)}` : 'refund date not stated in the tender'}
              </span>
            </span>
            <Button size="sm" icon={History} onClick={() => onOpen(i.id)}>History</Button>
            {canEdit && i.next_letter && i.tender_id && (
              <Button size="sm" variant="primary" icon={FileDown} loading={make.isPending && make.variables?.id === i.id} busyLabel="Writing the letter…"
                onClick={() => make.mutate({ id: i.id, letter: i.next_letter }, {
                  onSuccess: () => toast('Letter downloaded. Fill the marked places, sign and send it.'),
                  onError: (e) => toast(e.message, 'error'),
                })}>
                {LETTER[i.next_letter]}
              </Button>
            )}
          </li>
        ))}
      </ul></div>
    </section>
  );
}

function eventText(e) {
  if (e.kind === 'letter') return `${LETTER[e.detail] || 'Letter'} made`;
  if (e.kind === 'created') return `Recorded as “${statusOf(e.detail).label}”`;
  return `Moved to “${statusOf(e.detail).label}”`;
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
    <Sheet open onClose={onClose} title={`${kindLabel(record.kind)} ${formatINRShort(record.amount_inr) || ''}`}>
      <div className="stack">
        <div className="stack-sm small">
          <span><span className="strong">Due back:</span> {record.refund_due_on ? formatDate(record.refund_due_on) : 'not stated'}</span>
          {record.refund_rule && <span className="muted">{record.refund_rule}</span>}
        </div>
        {canEdit && open && (
          <div className="stack-sm">
            <h3>Letters</h3>
            <p className="small muted">Each letter is a Word file on your letterhead. It states only what is recorded here and in the tender.</p>
            <div className="row">
              {letters.map((l, n) => (
                <Button key={l} size="sm" icon={FileDown} variant={t.data?.next_letter === l ? 'primary' : 'secondary'}
                  disabled={t.isLoading || (n > 0 && !sent.includes(letters[n - 1]))}
                  loading={make.isPending && make.variables?.letter === l} busyLabel="Writing the letter…"
                  onClick={() => { setError(''); make.mutate({ id: record.id, letter: l }, { onError: (e) => setError(e.message) }); }}>
                  {LETTER[l]}
                </Button>
              ))}
            </div>
            {error && <Notice tone="fail">{error}</Notice>}
          </div>
        )}
        <div className="stack-sm">
          <h3>History</h3>
          {t.isLoading ? <SkeletonList rows={2} h={36} /> : t.isError ? <ErrorState error={t.error} onRetry={t.refetch} /> : events.length === 0 ? (
            <p className="small muted">No changes recorded yet.</p>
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
