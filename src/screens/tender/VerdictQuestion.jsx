import { useState } from 'react';
import { Button, Field, Notice, useToast } from '../../ui';
import { canEdit, useSaveVerdictFeedback, useVerdictFeedback } from '../../data/platform';
import { useAuth } from '../../context/AuthContext';
import { titleCaseSlug } from '../../lib/format';

/** After a won or lost result: was our eligibility verdict right? */
export function VerdictQuestion({ tenderId }) {
  const { user } = useAuth();
  const q = useVerdictFeedback(tenderId);
  const save = useSaveVerdictFeedback(tenderId);
  const { toast } = useToast();
  const [no, setNo] = useState(false);
  const [reason, setReason] = useState('');
  const [wrong, setWrong] = useState([]);
  if (!q.data?.ask || !canEdit(user)) return null;

  const answer = (body) => save.mutate(body, { onSuccess: () => toast('Thank you. This makes the next check better.') });
  const toggle = (id) => setWrong((w) => (w.includes(id) ? w.filter((x) => x !== id) : [...w, id]));
  return (
    <section className="panel panel-pad stack" aria-labelledby="vq-title">
      <div className="row-between">
        <div className="stack-sm grow">
          <h2 id="vq-title">Was our eligibility verdict right?</h2>
          <p className="small muted">We said: {titleCaseSlug(q.data.verdict.toLowerCase().replace(/_/g, '-'))}. You now know the result.</p>
        </div>
        {!no && (
          <div className="row">
            <Button loading={save.isPending} onClick={() => answer({ was_right: true })}>Yes, it was right</Button>
            <Button onClick={() => setNo(true)}>No</Button>
          </div>
        )}
      </div>
      {no && (
        <form className="stack" onSubmit={(e) => { e.preventDefault(); answer({ was_right: false, reason: reason.trim() || null, wrong_requirement_ids: wrong }); }}>
          {q.data.clauses.length > 0 && (
            <fieldset className="stack-sm" style={{ border: 0, margin: 0, padding: 0 }}>
              <legend className="small strong">Which clauses did we get wrong?</legend>
              {q.data.clauses.map((c) => (
                <label key={c.requirement_id} className="check">
                  <input type="checkbox" checked={wrong.includes(c.requirement_id)} onChange={() => toggle(c.requirement_id)} />
                  <span className="small">{c.title} <span className="faint">(we said: {c.status === 'COMPLIANT' ? 'you meet it' : 'you don’t meet it'})</span></span>
                </label>
              ))}
            </fieldset>
          )}
          <Field label="What happened?" hint="For example, the reason in the department’s rejection letter.">
            {(p) => <textarea className="input" rows={2} maxLength={1000} value={reason} onChange={(e) => setReason(e.target.value)} {...p} />}
          </Field>
          <div className="row">
            <Button type="submit" variant="primary" loading={save.isPending}>Send</Button>
            <Button variant="ghost" onClick={() => setNo(false)}>Back</Button>
          </div>
        </form>
      )}
      {save.isError && <Notice tone="fail">{save.error.message}</Notice>}
    </section>
  );
}
