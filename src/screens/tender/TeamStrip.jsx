import { useState } from 'react';
import { Link } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { MessageSquare, Trash2, CheckCircle2 } from 'lucide-react';
import { Badge, Button, ErrorState, useToast } from '../../ui';
import api from '../../services/api';
import '../platform.css';
import { canEdit, canManage } from '../../data/platform';
import { useAuth } from '../../context/AuthContext';
import { msg, tx, txCount } from '../../lib/i18n';

const STATUS_META = {
  draft: { label: msg('Draft'), tone: null },
  in_review: { label: msg('In review'), tone: 'warn' },
  approved_to_submit: { label: msg('Approved to submit'), tone: 'pass' },
};

export function TeamStrip({ tenderId }) {
  const qc = useQueryClient();
  const { toast } = useToast();
  const { user } = useAuth();
  const editable = canEdit(user);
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
      toast(tx('Saved'));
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
          <h2 style={{ margin: 0, fontSize: 14 }}>{tx('Team notes and sign-off')}</h2>
          <Badge tone={meta.tone} icon={data.review_status === 'approved_to_submit' ? CheckCircle2 : undefined}>
            {tx(meta.label)}
          </Badge>
          {data.comments.length > 0 && <span className="xsmall muted">{txCount(data.comments.length, 'note')}</span>}
        </div>
      </summary>
      <div className="panel-body stack">
        {q.isError && <ErrorState title={tx('Team notes didn’t load.')} error={q.error} onRetry={q.refetch} />}
        <div className="row" style={{ gap: 10, flexWrap: 'wrap' }}>
          <label className="row xsmall muted" style={{ gap: 6 }}>
            <span>{tx('Sign-off:')}</span>
            <select
              className="input"
              style={{ width: 'auto', padding: '4px 8px' }}
              value={data.review_status}
              disabled={!editable || !q.data}
              onChange={(e) => updateReview(e.target.value, data.assigned_to_user_id)}
            >
              <option value="draft">{tx('Draft')}</option>
              <option value="in_review">{tx('In review')}</option>
              <option value="approved_to_submit">{tx('Approved to submit')}</option>
            </select>
          </label>
          <label className="row xsmall muted" style={{ gap: 6 }}>
            <span>{tx('Assigned to:')}</span>
            <select
              className="input"
              style={{ width: 'auto', padding: '4px 8px' }}
              value={data.assigned_to_user_id || ''}
              disabled={!editable || !q.data}
              onChange={(e) => updateReview(data.review_status, e.target.value || null)}
            >
              <option value="">{tx('Unassigned')}</option>
              {data.members.map((m) => (
                <option key={m.id} value={m.id}>{m.name}</option>
              ))}
            </select>
          </label>
          {canManage(user) && data.members.length === 1 && <Link to="/settings" className="small">{tx('Invite people')}</Link>}
        </div>

        {editable && <form onSubmit={submitComment} className="row" style={{ gap: 8, flexWrap: 'wrap' }}>
          <input
            className="input"
            aria-label={tx('Clause, optional')}
            placeholder={tx('Clause, e.g. 4.2')}
            value={clauseRef}
            onChange={(e) => setClauseRef(e.target.value)}
            style={{ width: 170 }}
            maxLength={80}
          />
          <input
            className="input grow team-note"
            aria-label={tx('Note for your team')}
            placeholder={tx('Add a note for your team…')}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            maxLength={2000}
          />
          <Button type="submit" size="sm" variant="primary" loading={posting} disabled={!note.trim()}>
            {tx('Add note')}
          </Button>
        </form>}

        {data.comments.length > 0 && (
          <div className="stack-sm">
            {data.comments.map((c) => (
              <div key={c.id} className="row-between" style={{ padding: '8px 0', borderTop: '1px solid var(--rule)', gap: 10 }}>
                <div className="small grow">
                  <strong>{c.author_name}</strong>
                  {c.clause_ref && <> · <Badge>{c.clause_ref}</Badge></>}
                  <p style={{ margin: '3px 0 0' }}>{c.body}</p>
                </div>
                {c.can_delete && <button
                  type="button"
                  className="icon-btn"
                  aria-label={tx('Delete note')}
                  onClick={() => removeComment(c.id)}
                >
                  <Trash2 size={13} />
                </button>}
              </div>
            ))}
          </div>
        )}
      </div>
    </details>
  );
}

