import { BellPlus, BellRing, CalendarPlus, MessageCircle } from 'lucide-react';
import { Button, useToast } from '../../ui';
import { useFollow, useWatches } from '../../data/messages';
import { useCan } from '../../data/platform';
import { closingInfo, formatDateTime, formatINRShort } from '../../lib/format';
import { tx } from '../../lib/i18n';

const ics = (s) => String(s).replace(/([\\,;])/g, '\\$1').replace(/\r?\n/g, '\\n');
const stamp = (d) => d.toISOString().replace(/[-:]|\.\d{3}/g, '');

/** A calendar entry at the closing time, with reminders three days and one day before. */
export function calendarFile(t, url) {
  const at = t.dates?.bid_submission_end;
  const dateOnly = /^\d{4}-\d{2}-\d{2}$/.test(at);
  const start = new Date(dateOnly ? `${at}T00:00:00+05:30` : at);
  const day = (d) => d.toISOString().slice(0, 10).replace(/-/g, '');
  const when = dateOnly ? [`DTSTART;VALUE=DATE:${at.replace(/-/g, '')}`, `DTEND;VALUE=DATE:${day(new Date(new Date(`${at}T00:00:00Z`).getTime() + 864e5))}`]
    : [`DTSTART:${stamp(new Date(start.getTime() - 30 * 60e3))}`, `DTEND:${stamp(start)}`];
  const alarm = (days) => ['BEGIN:VALARM', 'ACTION:DISPLAY', `DESCRIPTION:${ics(t.title)}`, `TRIGGER:-P${days}D`, 'END:VALARM'];
  return ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//BidBharo//Tenders//EN', 'BEGIN:VEVENT', `UID:${t.irn}@bidbharo`, `DTSTAMP:${stamp(new Date())}`,
    ...when, `SUMMARY:${ics(`${tx('Bid closes')}: ${t.title}`)}`, `DESCRIPTION:${ics(url)}`, `URL:${url}`, ...alarm(3), ...alarm(1), 'END:VEVENT', 'END:VCALENDAR'].join('\r\n');
}

/** Free ways to not miss a listed tender: a reminder, a calendar entry, a message to a partner. */
export function KeepTrack({ irn, t }) {
  const watches = useWatches();
  const follow = useFollow();
  const { toast } = useToast();
  const can = useCan();
  const closes = t.dates?.bid_submission_end;
  if (closingInfo(closes).tone === 'closed') return null;
  const on = Boolean(watches.data?.some((w) => w.irn === irn));
  const page = `${window.location.origin}/explore/${encodeURIComponent(irn)}`;

  const toggle = () => follow.mutate({ irn, on: !on }, {
    onSuccess: () => toast(on ? tx('You will get no reminders for this tender.') : tx('We will remind you before it closes. Choose the days in Settings.')),
    onError: (e) => toast(e.message, 'error'),
  });
  const share = [t.title, t.value_inr && `${tx('Value')}: ${formatINRShort(t.value_inr)}`, closes && `${tx('Closes')}: ${formatDateTime(closes)}`, page].filter(Boolean).join('\n');
  const calendar = () => {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([calendarFile({ ...t, irn }, page)], { type: 'text/calendar' }));
    a.download = `tender-${irn}.ics`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };

  return (
    <div className="row" role="group" aria-label={tx('Keep track of this tender')}>
      {!t.tender_id && closes && (on || can.edit) && (
        <Button size="sm" icon={on ? BellRing : BellPlus} aria-pressed={on} disabled={!can.edit} loading={follow.isPending} onClick={toggle}>{on ? tx('Following') : tx('Remind me before it closes')}</Button>
      )}
      {closes && <Button size="sm" variant="ghost" icon={CalendarPlus} onClick={calendar}>{tx('Add to calendar')}</Button>}
      <Button size="sm" variant="ghost" icon={MessageCircle} as="a" href={`https://wa.me/?text=${encodeURIComponent(share)}`} target="_blank" rel="noreferrer">{tx('Send on WhatsApp')}</Button>
    </div>
  );
}
