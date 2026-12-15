import { FileDiff } from 'lucide-react';
import { Badge, EmptyState, ErrorState, SkeletonList } from '../../ui';
import { useCorrigenda } from '../../data/hooks';
import { formatDate } from '../../lib/format';
import { AddFilesButton } from './AddFilesButton';

const IMPACT = {
  deadline_extension: ['Date changed', 'navy'],
  financial_criteria: ['Money or eligibility changed', 'warn'],
  scope_change: ['Scope changed', 'warn'],
  major: ['Major change', 'fail'],
  minor: ['Minor change', null],
};

export function ChangesTab({ t }) {
  const changes = useCorrigenda(t.id);
  const upload = <AddFilesButton tenderId={t.id} unlocked={t.unlocked} category="corrigendum" accept=".pdf,.docx" label="Upload corrigendum" variant="primary" />;

  if (changes.isLoading) return <SkeletonList rows={3} />;
  if (changes.isError) return <ErrorState error={changes.error} onRetry={changes.refetch} />;
  const list = changes.data || [];

  if (!list.length) {
    return (
      <EmptyState icon={FileDiff} title="No changes yet" actions={upload}>
        When the department issues a corrigendum or addendum, upload it here. We show what changed and recheck your eligibility against the new terms.
      </EmptyState>
    );
  }

  return (
    <div className="stack">
      <div className="row-between">
        <p className="muted">{list.length} {list.length === 1 ? 'change' : 'changes'} from corrigenda.</p>
        {upload}
      </div>
      <section className="panel ledger">
        {list.map((c) => {
          const [label, tone] = IMPACT[c.impact_type] || IMPACT.minor;
          return (
            <article key={c.id} className="panel-body stack-sm">
              <div className="row-between">
                <span className="strong">{c.field_name}</span>
                <span className="row"><Badge tone={tone}>{label}</Badge><span className="xsmall faint">{formatDate(c.created_at)}</span></span>
              </div>
              {c.impact_summary && <p className="small">{c.impact_summary}</p>}
              <div className="small diff">
                <p><span className="muted">Was: </span><del>{c.original_text || '—'}</del></p>
                <p><span className="muted">Now: </span><ins>{c.updated_text || '—'}</ins></p>
              </div>
            </article>
          );
        })}
      </section>
    </div>
  );
}
