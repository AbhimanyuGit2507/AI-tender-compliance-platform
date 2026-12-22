import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { MessageSquare, Trash2, CheckCircle2 } from 'lucide-react';
import { Badge, Button, useToast } from '../../ui';
import api from '../../services/api';

const STATUS_META = {
  draft: { label: 'Draft', tone: null },
  in_review: { label: 'In Review', tone: 'warn' },
  approved_to_submit: { label: 'Approved to Submit', tone: 'pass' },
};

export function TeamStrip({ tenderId }) {
  const qc = useQueryClient();
  const { toast } = useToast();
  const [note, setNote] = useState('');
  const [clauseRef, setClauseRef] = useState('');
  const [posting, setPosting] = useState(false);

  const q = useQuery({
    queryKey: ['tender-team', tenderId],
    queryFn: () => api.getTenderTeam(tenderId),
    enabled: Boolean(tenderId),
  });

  const data = q.data || { review_status: 'draft', assigned_to_user_id: null, members: [], comments: [] };
  const meta = STATUS_META[data.review_status] || STATUS_META.draft;

  const updateReview = async (nextStatus, nextAssignee) => {
    try {
      await api.updateTenderReview(tenderId, {
        review_status: nextStatus,
        assigned_to_user_id: nextAssignee || null,
      });
      await qc.invalidateQueries({ queryKey: ['tender-team', tenderId] });
      toast('Review status updated');
    } catch (e) {
      toast(e.message, 'error');
    }
  };

  const submitComment = async (e) => {
    e.preventDefault();
    if (!note.trim()) return;
    setPosting(true);
    try {
      await api.addTenderComment(tenderId, { body: note.trim(), clause_ref: clauseRef.trim() || null });
      setNote('');
      setClauseRef('');
      await qc.invalidateQueries({ queryKey: ['tender-team', tenderId] });
    } catch (err) {
      toast(err.message, 'error');
    } finally {
      setPosting(false);
    }
  };

  const removeComment = async (cid) => {
    try {
      await api.deleteTenderComment(tenderId, cid);
      await qc.invalidateQueries({ queryKey: ['tender-team', tenderId] });
    } catch (err) {
      toast(err.message, 'error');
    }
  };

  return (
    <details className="panel" style={{ marginTop: 20 }}>
      <summary className="panel-head" style={{ cursor: 'pointer', listStyle: 'none' }}>
        <div className="row" style={{ gap: 8 }}>
          <MessageSquare size={15} aria-hidden="true" />
          <h2 style={{ margin: 0, fontSize: 14 }}>Team Notes &amp; Sign-Off</h2>
          <Badge tone={meta.tone} icon={data.review_status === 'approved_to_submit' ? CheckCircle2 : undefined}>
            {meta.label}
          </Badge>
          {data.comments.length > 0 && <span className="xsmall muted">{data.comments.length} note(s)</span>}
        </div>
      </summary>
      <div className="panel-body stack">
        <div className="row" style={{ gap: 10, flexWrap: 'wrap' }}>
          <label className="row xsmall muted" style={{ gap: 6 }}>
            <span>Sign-off:</span>
            <select
              className="input"
              style={{ width: 'auto', padding: '4px 8px' }}
              value={data.review_status}
              onChange={(e) => updateReview(e.target.value, data.assigned_to_user_id)}
            >
              <option value="draft">Draft</option>
              <option value="in_review">In Review</option>
              <option value="approved_to_submit">Approved to Submit</option>
            </select>
          </label>
          <label className="row xsmall muted" style={{ gap: 6 }}>
            <span>Assignee:</span>
            <select
              className="input"
              style={{ width: 'auto', padding: '4px 8px' }}
              value={data.assigned_to_user_id || ''}
              onChange={(e) => updateReview(data.review_status, e.target.value || null)}
            >
              <option value="">Unassigned</option>
              {data.members.map((m) => (
                <option key={m.id} value={m.id}>{m.name}</option>
              ))}
            </select>
          </label>
        </div>

        <form onSubmit={submitComment} className="row" style={{ gap: 8, flexWrap: 'wrap' }}>
          <input
            className="input"
            placeholder="Clause (optional, e.g. Cl. 4.2)"
            value={clauseRef}
            onChange={(e) => setClauseRef(e.target.value)}
            style={{ width: 170 }}
            maxLength={80}
          />
          <input
            className="input grow"
            placeholder="Add an internal team note…"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            maxLength={2000}
          />
          <Button type="submit" size="sm" variant="primary" loading={posting} disabled={!note.trim()}>
            Add note
          </Button>
        </form>

        {data.comments.length > 0 && (
          <div className="stack-sm">
            {data.comments.map((c) => (
              <div key={c.id} className="row-between" style={{ padding: '8px 0', borderTop: '1px solid var(--border-subtle)', gap: 10 }}>
                <div className="small grow">
                  <strong>{c.author_name}</strong>
                  {c.clause_ref && <> · <Badge>{c.clause_ref}</Badge></>}
                  <p style={{ margin: '3px 0 0' }}>{c.body}</p>
                </div>
                <button
                  type="button"
                  className="icon-btn"
                  aria-label="Delete note"
                  onClick={() => removeComment(c.id)}
                >
                  <Trash2 size={13} />
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
    </details>
  );
}

