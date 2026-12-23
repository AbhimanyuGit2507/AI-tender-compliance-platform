import { useState } from 'react';
import { AlertCircle, AlertTriangle, CheckCircle2, ShieldCheck } from 'lucide-react';
import { Badge, Button, Notice, useToast } from '../../../ui';
import { useFinalCheck } from '../../../data/hooks';
import { pluralize } from '../../../lib/format';
import { Source } from './Source';

const LOOK = { blocker: { tone: 'fail', icon: AlertCircle, label: 'Must fix' }, warning: { tone: 'warn', icon: AlertTriangle, label: 'Check' }, ok: { tone: 'pass', icon: CheckCircle2, label: 'Fine' } };

function Check({ c }) {
  const s = LOOK[c.severity];
  return (
    <li className="shield-row">
      <Badge tone={s.tone} icon={s.icon}>{s.label}</Badge>
      <div className="small">
        <p className="strong">{c.title}</p>
        {c.detail && <p className="muted">{c.detail}</p>}
        {c.how_to_fix && <p>{c.how_to_fix}</p>}
        {c.citation && <Source cite={c.citation} />}
      </div>
    </li>
  );
}

const FIRST = 4;

/** Every reason we know a bid gets rejected. "Ready" shows only when no "must fix" is open and every line without a paper is settled. */
export function ShieldPanel({ tenderId, pack }) {
  const [all, setAll] = useState(false);
  const deep = useFinalCheck(tenderId);
  const { toast } = useToast();
  const extra = (deep.data?.checks || []).filter((c) => c.id.startsWith('suggestion.'));
  const open = [...pack.checks.filter((c) => c.severity === 'blocker'), ...pack.checks.filter((c) => c.severity === 'warning'), ...extra];
  const fine = pack.checks.filter((c) => c.severity === 'ok');
  const blockers = open.filter((c) => c.severity === 'blocker').length;
  const ready = pack.ready && pack.reviewed !== false;
  const unread = pack.ready && !ready;
  const drafted = pack.items.some((x) => x.ai && x.has_document && x.state !== 'left_out');

  return (
    <section className="panel" aria-label="Rejection check">
      <div className="panel-head">
        <h2>Before you submit</h2>
        <Badge tone={ready ? 'pass' : unread ? 'warn' : 'fail'} icon={ready ? ShieldCheck : unread ? AlertTriangle : AlertCircle}>{ready ? 'Ready to submit' : unread ? 'Read the lines below' : `${blockers} to fix`}</Badge>
      </div>
      {ready && (
        <div className="panel-body"><Notice tone="pass">Nothing we can check blocks this bid. Read every page once more, then sign and upload it on the portal.</Notice></div>
      )}
      {open.length > 0 && <ul className="shield-list">{(all ? open : open.slice(0, FIRST)).map((c) => <Check key={c.id} c={c} />)}</ul>}
      {open.length > FIRST && !all && <div className="pack-add"><Button size="sm" variant="ghost" onClick={() => setAll(true)}>Show all {open.length}</Button></div>}
      {fine.length > 0 && (
        <details className="shield-fine">
          <summary>{pluralize(fine.length, 'check')} passed</summary>
          <ul className="shield-list">{fine.map((c) => <Check key={c.id} c={c} />)}</ul>
        </details>
      )}
      {drafted && (
        <div className="shield-foot">
          <p className="small muted">{deep.data && !extra.length ? 'Compared with the tender. No suggestions.' : 'AI can compare your written sections with what the tender asks.'}</p>
          <Button size="sm" loading={deep.isPending} onClick={() => deep.mutate(undefined, { onError: (e) => toast(e.message, 'error') })}>
            {deep.data ? 'Compare again' : 'Compare written sections'}
          </Button>
        </div>
      )}
    </section>
  );
}
