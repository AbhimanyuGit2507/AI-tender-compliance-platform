import { useState } from 'react';
import { CheckCircle2, Plus, Undo2 } from 'lucide-react';
import { Badge, Button, Notice, useToast } from '../../../ui';
import { useUpdatePack } from '../../../data/bidpack';
import { byPage, coverOf } from '../../../lib/bidpack';
import { Source } from './Source';

const SHORT = 8; // more lines than this start folded, with the first few open

/** Lines of the tender that ask for something and have no paper in the bid file. The user settles each one. */
export function LinesPanel({ tenderId, pack }) {
  const [all, setAll] = useState(false);
  const update = useUpdatePack(tenderId);
  const { toast } = useToast();
  const lines = pack.lines || [];
  const open = lines.filter((x) => !x.choice);
  const settled = lines.filter((x) => x.choice);
  const unread = pack.unread && !pack.unread.read ? pack.unread : null;
  if (!lines.length && !unread) return null;

  const busy = (id) => update.isPending && id in (update.variables?.lines || {});
  const say = (id, choice, done) => update.mutate({ lines: { [id]: choice } }, { onSuccess: (next) => done && toast(done(next)), onError: (e) => toast(e.message, 'error') });
  const shown = all || open.length <= SHORT ? open : open.slice(0, 5);

  return (
    <section className="panel" aria-label="Lines we did not turn into a paper">
      <div className="panel-head">
        <h2>Lines we did not turn into a paper</h2>
        <Badge tone={open.length || unread ? 'warn' : 'pass'} icon={open.length || unread ? undefined : CheckCircle2}>{open.length ? `${open.length} to read` : unread ? 'Pages to read' : 'All read'}</Badge>
      </div>
      {(unread || open.length > 0) && (
        <div className="panel-body stack line-top">
          {unread && <Notice tone="warn" action={<Button size="sm" loading={busy(unread.id)} onClick={() => say(unread.id, 'read')}>I have read them</Button>}>
            Some pages are scans or have damaged text, so we may have missed a paper there. Read them yourself: {unread.files.map((f) => `${f.filename}, ${f.count > 1 ? 'pages' : 'page'} ${f.pages}`).join('; ')}.
          </Notice>}
          {open.length > 0 && <p className="small muted">The tender asks for something in these lines, and we have no paper for it. Add it, or say it is not needed.</p>}
        </div>
      )}
      {byPage(shown).map(([key, page, group]) => (
        <div key={key} className="line-page">
          <p className="xsmall strong muted">{page}</p>
          <ul className="pack-list">
            {group.map((x) => (
              <li key={x.id} className="line-row">
                <div className="small"><p>{x.text}</p><Source cite={x.source} /></div>
                <div className="pack-actions">
                  <Button size="sm" icon={Plus} aria-label={`Add as a paper: ${x.title}`} loading={busy(x.id)} onClick={() => say(x.id, 'paper', (next) => `Added to ${coverOf(next, `line-${x.id}`) || 'your bid file'}. Upload it there.`)}>Add as a paper</Button>
                  <Button size="sm" variant="ghost" aria-label={`Not needed: ${x.title}`} disabled={busy(x.id)} onClick={() => say(x.id, 'not_needed')}>Not needed</Button>
                </div>
              </li>
            ))}
          </ul>
        </div>
      ))}
      {shown.length < open.length && <div className="pack-add"><Button size="sm" variant="ghost" onClick={() => setAll(true)}>Show all {open.length}</Button></div>}
      {settled.length > 0 && (
        <details className="shield-fine">
          <summary>{settled.length} settled</summary>
          <ul className="pack-list">
            {settled.map((x) => (
              <li key={x.id} className="line-row">
                <div className="small"><p className="muted">{x.title}</p><p className="xsmall">{x.choice === 'paper' ? 'Added as a paper' : 'Not needed'}</p></div>
                <Button size="sm" variant="ghost" icon={Undo2} aria-label={`Undo: ${x.title}`} loading={busy(x.id)} onClick={() => say(x.id, null)}>Undo</Button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
