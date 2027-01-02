import { useState } from 'react';
import { Link, Navigate, useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, MoreHorizontal, RotateCcw, Trash2, ExternalLink, Languages } from 'lucide-react';
import { Button, Countdown, Dialog, ErrorState, Menu, MenuItem, Money, Notice, Skeleton, Steps, Thinking, Working, useOpenTabInView, useToast } from '../../ui';
import { useElapsed } from '../../ui/Working';
import { useCredits, useDeleteTender, useImportTender, useReadAgain, useRefreshAfterReading, useTender, useUpdateTender } from '../../data/hooks';
import { useCan } from '../../data/platform';
import { costState } from '../../lib/costState';
import { readLabel, readStep } from '../../lib/waiting';
import { formatDateTime, formatINR, formatINRShort } from '../../lib/format';
import { LANGUAGE_COSTS } from '../../data/tender';
import { useTitle } from '../../lib/useTitle';
import { ACTION_LABELS } from '../../lib/resume';
import { useShell } from '../../app/shellContext';
import { NextActionButton, OutcomeDialog, StageSelect, TenderStatus } from '../shared/TenderBits';
import { EditorsOnly } from '../shared/ForEditors';
import { PdfSheet } from './PdfSheet';
import { PdfCtx } from './pdfContext';
import { OverviewTab } from './OverviewTab';
import { EligibilityTab } from './EligibilityTab';
import { DocumentsTab } from './DocumentsTab';
import { BoqTab } from './BoqTab';
import { ChangesTab } from './ChangesTab';
import { BidFileTab } from './BidFileTab';
import { AskTab } from './AskTab';
import { StageRail } from './StageRail';
import { TeamStrip } from './TeamStrip';
import { LanguageDialog, LanguageLine, LanguageQuestion } from './TenderLanguage';
import { VerdictQuestion } from './VerdictQuestion';
import { msg, tx } from '../../lib/i18n';
import './tender.css';

const TABS = [
  { id: 'overview', label: msg('Overview'), C: OverviewTab },
  { id: 'ask', label: msg('Ask'), C: AskTab },
  { id: 'eligibility', label: msg('Eligibility'), C: EligibilityTab },
  { id: 'documents', label: msg('Documents to submit'), C: DocumentsTab },
  { id: 'boq', label: msg('BOQ'), C: BoqTab },
  { id: 'changes', label: msg('Changes'), C: ChangesTab },
  { id: 'bid-file', label: msg('Bid file'), C: BidFileTab },
];


export default function TenderPage() {
  const { id, tab } = useParams();
  const tender = useTender(id);
  // ?run=<action> comes back from Billing after a 402. It only prompts; the user still presses the paid button.
  const run = ACTION_LABELS[useSearchParams()[0].get('run')];
  const [pdf, setPdf] = useState(null);
  const [pickLanguage, setPickLanguage] = useState(false);
  const t = tender.data;
  const can = useCan();
  useTitle(t ? t.title : tx('Tender'));
  useRefreshAfterReading(t);

  const active = TABS.find((x) => x.id === tab);
  if (!active) return <Navigate to={`/tenders/${id}/overview`} replace />;

  if (tender.isLoading) {
    return (
      <div className="page" aria-busy="true">
        <Skeleton h={28} w="60%" />
        <div className="stack mt-4"><Skeleton h={18} w="40%" /><Skeleton h={200} /></div>
      </div>
    );
  }
  if (tender.isError) {
    return (
      <div className="page">
        <ErrorState
          title={tender.error?.status === 404 ? tx('This tender doesn’t exist or was deleted.') : undefined}
          error={tender.error}
          onRetry={tender.error?.status === 404 ? undefined : tender.refetch}
        />
        <p className="center"><Link to="/tenders">{tx('Back to my tenders')}</Link></p>
      </div>
    );
  }

  const openPage = (page, highlight, docId) => setPdf({ page: Number(page) || 1, highlight, docId });

  return (
    <PdfCtx.Provider value={openPage}>
      <Header t={t} tab={tab} showTabs={!t.processing && !t.failed && !t.needsLanguage && !t.notRead} onLanguage={() => setPickLanguage(true)} />
      <div className="page tp-body" role="region" aria-label={tx(active.label)}>
        {run && !t.processing && !t.failed && (
          <Notice className="mb-4">{tx('Credits added. Press the button below to {run}. Nothing is charged until you press it.', { run: tx(run) })}</Notice>
        )}
        {t.processing ? <Processing t={t} /> : t.failed ? <Failed t={t} /> : t.notRead ? <NotRead t={t} /> : t.needsLanguage && t.language?.ask ? <LanguageQuestion t={t} /> : (
          <>
            {t.language?.ask && can.edit ? <LanguageQuestion t={t} /> : <LanguageLine t={t} onChange={() => setPickLanguage(true)} />}
            <ReadingMore t={t} />
            {['won', 'lost'].includes(t.stage) && t.unlocked.includes('eligibility') && <VerdictQuestion tenderId={t.id} />}
            <active.C t={t} />
            {tab !== 'ask' && <TeamStrip tenderId={t.id} />}
          </>
        )}
      </div>
      {pickLanguage && <LanguageDialog t={t} open onClose={() => setPickLanguage(false)} />}
      <PdfSheet tenderId={t.id} pageCount={t.pageCount} documents={t.documents} state={pdf} onClose={() => setPdf(null)} onPage={(p) => setPdf((s) => ({ ...s, page: p }))} />
    </PdfCtx.Provider>
  );
}

function Header({ t, tab, showTabs, onLanguage }) {
  const s = t.summary;
  const del = useDeleteTender();
  const navigate = useNavigate();
  const can = useCan();
  const { toast } = useToast();
  const [confirm, setConfirm] = useState(false);
  // The server refunds a paid read when no file of the tender was read yet.
  const readComesBack = t.unlocked.includes('read') && !s.read_coverage && !t.documents.some((d) => d.status === 'done');
  const strip = useOpenTabInView(`${tab}${showTabs}`);
  const sub = [t.authority, t.refNo && tx('Ref. {refNo}', { refNo: t.refNo }), t.portal].filter(Boolean).join(' · ');
  const emdNote = s.emd_exemption_note || (t.emd && s.msme_emd_exempt ? tx('MSE may be exempt') : null);
  // Before the read is done nothing is "not found" yet.
  const unread = t.processing || t.failed || t.needsLanguage || t.notRead;
  const missing = t.processing ? tx('Reading…') : t.needsLanguage || t.notRead ? tx('Not read yet') : tx('Not found');

  return (
    <header className="tp-head">
      <div className="tp-head-inner">
        <Link to="/tenders" className="tp-back"><ArrowLeft aria-hidden="true" />{tx('My tenders')}</Link>
        <div className="tp-title-row">
          <div>
            <h1 className="tp-title">{t.title}</h1>
            {sub && <p className="tp-sub">{sub}</p>}
            {['won', 'lost'].includes(t.stage) && (t.outcome || can.edit) && <OutcomeLine t={t} canEdit={can.edit} />}
          </div>
          <div className="tp-actions">
            <TenderStatus tender={t} size="md" />
            <div className="row">
              {showTabs && <StageSelect tender={t} />}
              {showTabs && !(tab === 'eligibility' && !t.unlocked.includes('eligibility')) && !(tab === 'bid-file' && !t.unlocked.includes('bid_file')) && <NextActionButton tender={t} />}
              {(can.edit || t.sourceUrl) && <Menu
                label={tx('More actions')}
                trigger={(p) => <button type="button" className="icon-btn" aria-label={tx('More actions')} {...p}><MoreHorizontal aria-hidden="true" /></button>}
              >
                {t.sourceUrl && <MenuItem as="a" href={t.sourceUrl} target="_blank" rel="noreferrer" icon={ExternalLink}>{tx('Open on tender portal')}</MenuItem>}
                {can.edit && showTabs && !t.language?.ask && <MenuItem icon={Languages} onClick={onLanguage}>{t.language?.support ? tx('Read in {name}: change', { name: tx(t.language.read_as.name) }) : tx('Notice is in another language')}</MenuItem>}
                {can.manage && <MenuItem icon={Trash2} danger onClick={() => setConfirm(true)}>{tx('Delete tender')}</MenuItem>}
              </Menu>}
            </div>
          </div>
        </div>

        <StageRail t={t} />

        {(!unread || t.closingAt || t.value || t.emd) && <dl className="facts">
          <div className="fact fact-closes">
            <dt>{tx('Closes')}</dt>
            <dd>{t.closingAt || !unread ? <Countdown at={t.closingAt} /> : <span className="faint">{missing}</span>} {t.closingAt && <span className="faint small">{formatDateTime(t.closingAt)}</span>}</dd>
          </div>
          <div className="fact"><dt>{tx('Value')}</dt><dd><Money value={t.value} fallback={missing} /></dd></div>
          <div className="fact">
            <dt>{tx('EMD')}</dt>
            <dd>{t.emd ? formatINR(t.emd) : t.emd === 0 ? tx('Nil') : <span className="faint">{missing}</span>}{emdNote && <span className="faint small"> · {emdNote}</span>}</dd>
          </div>
          <div className="fact">
            <dt>{tx('Tender fee')}</dt>
            <dd>{s.tender_fee_display || (s.tender_fee_inr ? formatINR(s.tender_fee_inr) : s.stated?.tender_fee_inr || <span className="faint">{missing}</span>)}</dd>
          </div>
        </dl>}

        {showTabs && <nav ref={strip} className="tabs" aria-label={tx('Tender sections')}>
          {TABS.map((x) => (
            <Link key={x.id} to={`/tenders/${t.id}/${x.id}`} className="tab" aria-current={x.id === tab ? 'page' : undefined}>
              {tx(x.label)}
            </Link>
          ))}
        </nav>}
      </div>

      <Dialog
        open={confirm}
        onClose={() => setConfirm(false)}
        title={tx('Delete this tender?')}
        footer={
          <>
            <Button variant="ghost" onClick={() => setConfirm(false)}>{tx('Cancel')}</Button>
            <Button
              variant="danger"
              loading={del.isPending}
              onClick={() => del.mutate(t.id, {
                onSuccess: () => { toast(tx('Tender deleted')); navigate('/tenders', { replace: true }); },
                onError: (e) => toast(e.message, 'error'),
              })}
            >
              {tx('Delete tender')}
            </Button>
          </>
        }
      >
        <p>{readComesBack ? tx('This removes “{title}”. It has not been read yet, so its credits or free read come back.', { title: t.title }) : tx('This removes “{title}”, its eligibility check and bid file. Credits already used are not returned.', { title: t.title })}</p>
      </Dialog>
    </header>
  );
}

const PROC_STEPS = [msg('Uploaded'), msg('Reading pages'), msg('Finding requirements'), msg('Ready')];

// What the user is told as a read takes longer: slow reads are usually a restart on our side, which self-heals.
export function waitNote(seconds) {
  if (seconds < 180) return tx('Most tenders take 1–3 minutes, long ones more. You can leave this page. We keep working.');
  if (seconds < 480) return tx('Taking longer than usual. If our server restarted, the read is picked up again within a couple of minutes.');
  return tx('Still working. If it cannot finish, the read stops by itself and your credits or free read come back.');
}

function Processing({ t }) {
  const p = t.progress;
  const idx = readStep(p?.stage);
  const spent = useElapsed(true, p?.elapsed_seconds || 0);
  const label = readLabel(p, t.readsAhead);
  return (
    <div className="panel panel-pad processing">
      <h2>{tx('Reading this tender')}</h2>
      <p className="muted">{waitNote(spent)}</p>
      <div className="mt-5">{p ? <Working label={label} kind="read" progress={p} /> : <p className="working-label"><Thinking label={label} /></p>}</div>
      <div className="mt-5">
        <Steps steps={PROC_STEPS.map((step, i) => ({ label: tx(step), state: i < idx ? 'done' : i === idx ? 'active' : undefined }))} />
      </div>
    </div>
  );
}

/** A file added later is read while the rest of the tender stays usable. */
function ReadingMore({ t }) {
  const waiting = t.documents.filter((d) => ['queued', 'processing'].includes(d.status));
  if (!waiting.length) return null;
  const now = waiting.find((d) => d.status === 'processing') || waiting[0];
  return (
    <div className="panel panel-pad mb-4">
      <Working label={`${now.filename}: ${readLabel(t.progress && { ...t.progress, files: 1 })}`} kind="read_more" progress={t.progress} />
    </div>
  );
}

/** Brought in from the free read without an account, when today's free read was already used. */
function NotRead({ t }) {
  const can = useCan();
  const { toast } = useToast();
  const read = useReadAgain(t.id);
  const credits = useCredits();
  const cost = costState('read', { costs: credits.data?.costs, unlocked: t.unlocked, dailyFree: credits.data?.dailyFreeAvailable });
  return (
    <div className="panel panel-pad processing">
      <h2 className="h3">{tx('Not read yet')}</h2>
      <p className="muted mt-2">{tx('So far we have only made a short preview. Read the whole tender to see its conditions, documents and dates with page numbers.')}</p>
      <div className="row mt-4">
        {!can.edit ? <EditorsOnly /> : <Button variant="primary" cost={cost} loading={read.isPending} busyLabel={tx('Starting…')} onClick={() => read.mutate(undefined, { onError: (e) => e.status !== 402 && toast(e.message, 'error') })}>
          {tx('Read this tender')}
        </Button>}
      </div>
    </div>
  );
}

function Failed({ t }) {
  const can = useCan();
  const { openAddTender } = useShell();
  const { toast } = useToast();
  const again = useReadAgain(t.id);
  const credits = useCredits();
  const refunded = t.summary.credits_refunded;
  // The files are still here after a failure on our side, so the user need not find and upload them again.
  const imp = useImportTender();
  // The portal gave us no notice: get the files again. Reading what is here would cost credits and find nothing.
  const irn = t.status === 'error' && !t.documents.some((d) => ['nit', 'tender'].includes(d.category)) ? t.summary.itr_irn : null;
  const canReadAgain = t.status === 'error' && t.documents.length > 0 && !irn;
  const cost = costState('read', { costs: credits.data?.costs, unlocked: t.unlocked, dailyFree: credits.data?.dailyFreeAvailable });
  // With language support its extra went back too, and is charged again.
  // Read without language support, and nothing usable came out: offer to read it in its language.
  const found = t.isInvalidDoc && !t.language?.support && t.language?.declined ? t.language.detected : null;
  const withLanguage = cost.credits == null ? undefined : { ...cost, reason: 'charge', credits: cost.credits + (credits.data?.languageCosts?.language ?? LANGUAGE_COSTS.language), note: tx('Refunded if it fails') };
  const start = (language) => again.mutate(language, { onError: (e) => e.status !== 402 && toast(e.message, 'error') });
  return (
    <div className="panel panel-pad processing">
      <Notice tone="fail">
        <span className="strong">{tx('We couldn’t read this tender.')}</span>{' '}
        {found ? tx('It is in {name}, and without {name} support we could not make sense of it.', { name: tx(found.name) }) : t.failureReason || (t.isInvalidDoc ? tx('This file doesn’t look like a tender document.') : tx('The file may be scanned, locked or damaged.'))}
      </Notice>
      {t.status === 'error' || refunded != null ? (
        <p className="small muted mt-3">
          {refunded > 0 ? tx('{refunded} credits were returned to your balance.', { refunded }) : tx('Your free read for today was returned.')}
        </p>
      ) : null}
      {!found && !t.failureReason && <p className="muted mt-3">{tx('Upload the PDF or Word file downloaded from the tender portal, not a scan or photo.')}</p>}
      {!can.edit ? <div className="mt-4"><EditorsOnly /></div> : <div className="row mt-4">
        {found && (
          <Button variant="primary" icon={Languages} cost={withLanguage} loading={again.isPending} busyLabel={tx('Starting…')} onClick={() => start(found.code)}>
            {tx('Read in {name}', { name: tx(found.name) })}
          </Button>
        )}
        {canReadAgain && !found && (
          <Button variant="primary" icon={RotateCcw} cost={t.language?.support ? withLanguage : cost} loading={again.isPending} busyLabel={tx('Starting…')} onClick={() => start()}>
            {tx('Read again')}
          </Button>
        )}
        {irn && (
          <Button variant="primary" icon={RotateCcw} cost={cost} loading={imp.isPending} busyLabel={tx('Starting…')} onClick={() => imp.mutate(irn, { onError: (e) => e.status !== 402 && toast(e.message, 'error') })}>
            {tx('Get the files again')}
          </Button>
        )}
        <Button variant={canReadAgain || found || irn ? 'secondary' : 'primary'} onClick={openAddTender}>{canReadAgain ? tx('Upload another file') : tx('Upload again')}</Button>
      </div>}
    </div>
  );
}

function OutcomeLine({ t, canEdit }) {
  const update = useUpdateTender();
  const { toast } = useToast();
  const [editing, setEditing] = useState(false);
  const o = t.outcome || {};
  const parts = [];
  if (t.stage === 'won') parts.push(tx('Won'));
  else parts.push(o.rank ? tx('Lost at L{rank}', { rank: o.rank }) : tx('Lost'));
  if (o.our_quote_inr) parts.push(tx('your price {our_quote_inr}', { our_quote_inr: formatINRShort(o.our_quote_inr) }));
  if (t.stage === 'lost' && o.winning_quote_inr) parts.push(`L1 ${formatINRShort(o.winning_quote_inr)}`);
  if (t.stage === 'lost' && o.our_quote_inr && o.winning_quote_inr) {
    const gap = ((o.our_quote_inr - o.winning_quote_inr) / o.winning_quote_inr) * 100;
    parts.push(tx(gap >= 0 ? '{gap}% above L1' : '{gap}% below L1', { gap: Math.abs(gap).toFixed(1) }));
  }
  const save = (outcome) => update.mutate({ id: t.id, patch: { bid_stage: t.stage, outcome } }, {
    onSuccess: () => { setEditing(false); toast(tx('Saved')); },
    onError: (e) => toast(e.message, 'error'),
  });
  return (
    <div className="tp-sub">
      <span className={`strong ${t.stage === 'won' ? 'text-pass' : ''}`}>{parts.join(' · ')}</span>{' '}
      {canEdit && <button type="button" className="link-btn small" onClick={() => setEditing(true)}>{t.outcome ? tx('Edit result') : tx('Record the result')}</button>}
      {editing && <OutcomeDialog tender={t} stage={t.stage} editing saving={update.isPending} onClose={() => setEditing(false)} onSave={save} />}
    </div>
  );
}
