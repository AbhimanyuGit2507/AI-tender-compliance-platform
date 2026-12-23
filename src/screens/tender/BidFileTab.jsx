import { useState } from 'react';
import { Download, FileStack, RefreshCw, ClipboardCheck, AlertCircle, AlertTriangle, Info } from 'lucide-react';
import { Badge, Button, CostNote, ErrorState, Notice, SkeletonList, useToast } from '../../ui';
import { useCompileBid, useFinalCheck, useGeneratedDocs } from '../../data/hooks';
import { formatDateTime, titleCaseSlug } from '../../lib/format';
import { costState } from '../../lib/costState';
import { bidFileStale } from '../../lib/verdict';
import api from '../../services/api';
import { Paywall } from './Paywall';

const DOC_LABEL = {
  all: 'Complete bid file',
  cover_letter: 'Covering letter',
  technical_bid: 'Technical bid',
  compliance_statement: 'Compliance statement',
  undertaking: 'Undertakings',
  declarations: 'Declarations',
  experience_statement: 'Experience statement',
  financial_statement: 'Financial statement',
};

const SEVERITY = {
  critical: { icon: AlertCircle, tone: 'fail', label: 'Must fix' },
  warning: { icon: AlertTriangle, tone: 'warn', label: 'Check' },
  info: { icon: Info, tone: null, label: 'Note' },
};

export function BidFileTab({ t }) {
  const unlocked = t.unlocked.includes('bid_file');
  const compile = useCompileBid(t.id);
  const docs = useGeneratedDocs(t.id, unlocked);
  const check = useFinalCheck(t.id);
  const { toast } = useToast();
  const [downloading, setDownloading] = useState(null);

  if (!unlocked) {
    return (
      <div className="stack">
        {!t.unlocked.includes('eligibility') && (
          <Notice tone="info">Check eligibility first, so you don’t prepare a bid you can’t submit.</Notice>
        )}
        <Paywall
          title="Make your bid file"
          icon={FileStack}
          points={[
            'Covering letter, declarations and undertakings in the formats this tender asks for.',
            'Filled from your company papers and letterhead, as Word files you can edit.',
            'A final check that flags anything missing before you sign and upload.',
          ]}
          costKey="bid_file"
          label="Make bid file"
          pending={compile.isPending}
          action={() => compile.mutateAsync().then(() => toast('Bid file made'))}
        />
      </div>
    );
  }

  if (docs.isLoading) return <SkeletonList rows={3} />;
  if (docs.isError) return <ErrorState error={docs.error} onRetry={docs.refetch} />;
  const list = docs.data || [];

  const download = async (d) => {
    setDownloading(d.id);
    try {
      const name = `${(DOC_LABEL[d.doc_type] || titleCaseSlug(d.doc_type)).replace(/\s+/g, '_')}_v${d.version_num}.docx`;
      await api.downloadDocxFile(t.id, d.id, name);
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setDownloading(null);
    }
  };

  const findings = check.data?.findings || [];

  return (
    <div className="stack">
      {bidFileStale(t.summary.bid_file_stale, list) && <Notice tone="warn">{t.summary.bid_file_stale.reason} Make it again before you submit.</Notice>}
      <div className="row-between">
        <p className="muted">Word files you can edit. Sign and stamp them before you upload to the portal.</p>
        <span className="cta-stack">
          <Button icon={RefreshCw} loading={compile.isPending} cost={costState('bid_file', { unlocked: t.unlocked })} costNote={false}
            onClick={() => compile.mutate(undefined, { onSuccess: () => toast('Bid file made again'), onError: (e) => e.status !== 402 && toast(e.message, 'error') })}>
            Make again
          </Button>
          <CostNote cost={costState('bid_file', { unlocked: t.unlocked })} />
        </span>
      </div>

      <section className="panel table-wrap" aria-label="Bid file documents">
        {list.length === 0 ? (
          <p className="panel-body muted">No documents yet. Select “Make again”.</p>
        ) : (
          <table className="table">
            <thead>
              <tr><th scope="col">Document</th><th scope="col">Version</th><th scope="col">Made</th><th scope="col"><span className="visually-hidden">Download</span></th></tr>
            </thead>
            <tbody>
              {list.map((d) => (
                <tr key={d.id}>
                  <td className="strong">{DOC_LABEL[d.doc_type] || titleCaseSlug(d.doc_type)}</td>
                  <td className="num">v{d.version_num}</td>
                  <td>{formatDateTime(d.created_at)}</td>
                  <td className="num">
                    <Button size="sm" icon={Download} loading={downloading === d.id} onClick={() => download(d)}>Download</Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="panel">
        <div className="panel-head">
          <h2>Before you submit</h2>
          <Button size="sm" icon={ClipboardCheck} loading={check.isPending}
            onClick={() => check.mutate(undefined, { onError: (e) => toast(e.message, 'error') })}>
            {check.data ? 'Check again' : 'Run final check'}
          </Button>
        </div>
        {!check.data ? (
          <p className="panel-body small muted">Checks the bid file against the tender for missing documents, wrong amounts and unsigned forms.</p>
        ) : findings.length === 0 ? (
          <div className="panel-body"><Notice tone="pass">No problems found. Read every page once more before you sign.</Notice></div>
        ) : (
          <div>
            <p className="panel-body small">
              {check.data.critical_blockers ? `${check.data.critical_blockers} must be fixed before you submit.` : 'Nothing blocks submission.'}
              {check.data.warnings ? ` ${check.data.warnings} to check.` : ''}
            </p>
            {findings.map((f, i) => {
              const s = SEVERITY[f.severity] || SEVERITY.info;
              return (
                <div key={i} className="check-row">
                  <Badge tone={s.tone} icon={s.icon}>{s.label}</Badge>
                  <div className="grow small">
                    <p className="strong">{f.issue}</p>
                    {f.resolution && <p className="muted">{f.resolution}</p>}
                  </div>
                  {f.clause_ref && <span className="xsmall faint">Clause {f.clause_ref}</span>}
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
