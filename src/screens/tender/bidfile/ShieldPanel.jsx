import { useState } from 'react';
import { AlertCircle, AlertTriangle, CheckCircle2, ShieldCheck, Undo2 } from 'lucide-react';
import { Badge, Button, Notice, Working, useToast } from '../../../ui';
import { useFinalCheck } from '../../../data/hooks';
import { useUpdatePack } from '../../../data/bidpack';
import { packStatus } from '../../../lib/bidpack';
import { pluralize } from '../../../lib/format';
import { Source } from './Source';

const LOOK = { blocker: { tone: 'fail', icon: AlertCircle, label: 'Must fix' }, warning: { tone: 'warn', icon: AlertTriangle, label: 'Check' }, ok: { tone: 'pass', icon: CheckCircle2, label: 'Fine' } };

const ICON = { pass: ShieldCheck, warn: AlertTriangle, fail: AlertCircle };

function Check({ c, actions }) {
  const s = LOOK[c.severity];
  return (
    <li className="shield-row">
      <Badge tone={s.tone} icon={s.icon}>{s.label}</Badge>
      <div className="small">
        <p className="strong">{c.title}</p>
        {c.detail && <p className="muted">{c.detail}</p>}
        {c.how_to_fix && <p>{c.how_to_fix}</p>}
        {c.citation && <Source cite={c.citation} />}
        {actions && <div className="pack-actions">{actions}</div>}
      </div>
    </li>
  );
}

const FIRST = 4;

/** Every reason we know a bid gets rejected. "Ready" shows only when no "must fix" is open and the user has settled every check a bid can be rejected for. */
export function ShieldPanel({ tenderId, pack }) {
  const [all, setAll] = useState(false);
  const deep = useFinalCheck(tenderId);
  const { toast } = useToast();
  const extra = (deep.data?.checks || []).filter((c) => c.id.startsWith('suggestion.'));
  const settled = pack.checks.filter((c) => c.settled);
  const rows = pack.checks.filter((c) => !c.settled);
  const open = [...rows.filter((c) => c.severity === 'blocker'), ...rows.filter((c) => c.severity === 'warning'), ...extra]; // those that hold the bid come first from the server
  const fine = rows.filter((c) => c.severity === 'ok');
  const status = packStatus(pack);
  const update = useUpdatePack(tenderId);
  const save = (patch) => update.mutate(patch, { onError: (e) => toast(e.message, 'error') });
  const busy = (group, id) => update.isPending && id in (update.variables?.[group] || {});
  const actions = (c) => {
    if (!c.holds) return null;
    const paper = c.id.startsWith('unsure.') && c.item_ids[0];
    if (paper) {
      return (
        <>
          <Button size="sm" aria-label={`It is needed: ${c.title}`} loading={busy('needed', paper)} onClick={() => save({ needed: { [paper]: true } })}>It is needed</Button>
          <Button size="sm" variant="ghost" aria-label={`Not needed: ${c.title}`} loading={busy('left_out', paper)} onClick={() => save({ left_out: { [paper]: '' } })}>Not needed</Button>
        </>
      );
    }
    return c.settle ? <Button size="sm" aria-label={`${c.settle}: ${c.title}`} loading={busy('checked', c.id)} onClick={() => save({ checked: { [c.id]: c.mark } })}>{c.settle}</Button> : null;
  };
  const drafted = pack.items.some((x) => x.ai && x.has_document && x.state !== 'left_out');

  return (
    <section className="panel" aria-label="Rejection check">
      <div className="panel-head">
        <h2>Before you submit</h2>
        <Badge tone={status.tone} icon={ICON[status.tone]}>{status.label}</Badge>
      </div>
      {status.tone === 'warn' && <p className="panel-body small muted">Nothing is left to fix. A bid can still be rejected for the points below, and only you can check them.</p>}
      {status.tone === 'pass' && (
        <div className="panel-body"><Notice tone="pass">Nothing we can check blocks this bid. Read every page once more, then upload it on the portal.</Notice></div>
      )}
      {open.length > 0 && <ul className="shield-list">{(all ? open : open.slice(0, FIRST)).map((c) => <Check key={c.id} c={c} actions={actions(c)} />)}</ul>}
      {open.length > FIRST && !all && <div className="pack-add"><Button size="sm" variant="ghost" onClick={() => setAll(true)}>Show all {open.length}</Button></div>}
      {settled.length > 0 && (
        <details className="shield-fine">
          <summary>{pluralize(settled.length, 'point')} checked by you</summary>
          <ul className="shield-list">{settled.map((c) => <Check key={c.id} c={c} actions={<Button size="sm" variant="ghost" icon={Undo2} aria-label={`Undo: ${c.title}`} loading={busy('checked', c.id)} onClick={() => save({ checked: { [c.id]: null } })}>Undo</Button>} />)}</ul>
        </details>
      )}
      {fine.length > 0 && (
        <details className="shield-fine">
          <summary>{pluralize(fine.length, 'check')} passed</summary>
          <ul className="shield-list">{fine.map((c) => <Check key={c.id} c={c} />)}</ul>
        </details>
      )}
      {drafted && (
        <div className="shield-foot">
          {deep.isPending ? <Working className="grow" kind="final_check" label="Comparing your written sections with the tender" /> : <><p className="small muted">{deep.data && !extra.length ? 'Compared with the tender. No suggestions.' : 'AI can compare your written sections with what the tender asks.'}</p>
          <Button size="sm" onClick={() => deep.mutate(undefined, { onError: (e) => toast(e.message, 'error') })}>
            {deep.data ? 'Compare again' : 'Compare written sections'}
          </Button></>}
        </div>
      )}
    </section>
  );
}
