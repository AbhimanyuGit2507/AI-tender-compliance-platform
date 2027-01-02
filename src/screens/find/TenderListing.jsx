import { useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, Download, ExternalLink, FileSearch, FileText } from 'lucide-react';
import { Button, Countdown, Dialog, ErrorState, Money, Notice, SkeletonList, VerdictStamp, useToast } from '../../ui';
import { useDownloadTenderFile, useImportTender, useListing } from '../../data/hooks';
import { useCan } from '../../data/platform';
import { formatDateTime, formatINR, titleCaseSlug } from '../../lib/format';
import { msg, tx, txCredits } from '../../lib/i18n';
import { useTitle } from '../../lib/useTitle';
import { EditorsOnly } from '../shared/ForEditors';
import { KeepTrack } from './KeepTrack';
import '../screens.css';
import '../tender/tender.css';

const DATES = [
  ['published', msg('Published')],
  ['prebid_meeting', msg('Pre-bid meeting')],
  ['document_download_end', msg('Documents close')],
  ['bid_submission_end', msg('Bid submission closes')],
  ['bid_opening', msg('Bid opening')],
];
const KINDS = { nit: msg('Notice'), bid_document: msg('Bid document'), boq: msg('BOQ'), corrigendum: msg('Corrigendum'), spec: msg('Specification') };

const size = (bytes) => (!bytes ? null : bytes < 1048576 ? `${Math.ceil(bytes / 1024)} KB` : `${(bytes / 1048576).toFixed(1)} MB`);

export default function TenderListing() {
  const { irn } = useParams();
  const listing = useListing(irn);
  const t = listing.data;
  useTitle(t ? t.title : tx('Tender'));

  if (listing.isLoading) return <div className="page" aria-busy="true"><SkeletonList rows={4} h={96} /></div>;
  if (listing.isError) {
    const gone = listing.error?.status === 404;
    return (
      <div className="page">
        <ErrorState title={gone ? tx('This tender is no longer listed.') : undefined} error={listing.error} onRetry={gone ? undefined : listing.refetch} />
        <p className="center"><Link to="/find">{tx('Back to Find tenders')}</Link></p>
      </div>
    );
  }
  return <Listing irn={irn} t={t} />;
}

function Listing({ irn, t }) {
  const sub = [(t.buyer?.chain || []).join(' / '), t.ref_no && tx('Ref. {no}', { no: t.ref_no }), t.source?.name].filter(Boolean).join(' · ');
  const dates = DATES.filter(([k]) => t.dates?.[k]);
  const extra = Object.entries(t.other_fields || {}).filter(([, v]) => v !== null && v !== '' && typeof v !== 'object');
  const where = [t.location?.district, titleCaseSlug(t.location?.state)].filter(Boolean).join(', ');

  return (
    <div className="page stack">
      <Link to="/find" className="tp-back"><ArrowLeft aria-hidden="true" />{tx('Find tenders')}</Link>
      <header className="stack-sm">
        <h1 className="tp-title">{t.title}</h1>
        {sub && <p className="tp-sub">{sub}</p>}
      </header>
      <dl className="facts">
        <div className="fact"><dt>{tx('Closes')}</dt><dd><Countdown at={t.dates?.bid_submission_end} /></dd></div>
        <div className="fact"><dt>{tx('Value')}</dt><dd><Money value={t.value_inr} fallback={tx('Not published')} /></dd></div>
        <div className="fact"><dt>{tx('EMD')}</dt><dd>{t.emd_inr ? formatINR(t.emd_inr) : <span className="faint">{tx('Not published')}</span>}</dd></div>
        <div className="fact"><dt>{tx('Tender fee')}</dt><dd>{t.fee_inr ? formatINR(t.fee_inr) : <span className="faint">{tx('Not published')}</span>}</dd></div>
        {where && <div className="fact"><dt>{tx('Place')}</dt><dd>{where}</dd></div>}
      </dl>
      <KeepTrack irn={irn} t={t} />

      {t.corrigenda?.length > 0 && (
        <Notice tone="info">{tx(t.corrigenda.length === 1 ? 'This tender has been changed once. Check the latest dates on the portal.' : 'This tender has been changed {n} times. Check the latest dates on the portal.', { n: t.corrigenda.length })}</Notice>
      )}

      <Analyse irn={irn} t={t} />
      <Documents irn={irn} t={t} />

      {t.description && (
        <section className="panel panel-pad stack-sm">
          <h2>{tx('Description')}</h2>
          <p>{t.description}</p>
        </section>
      )}

      {(dates.length > 0 || extra.length > 0) && (
        <section className="panel panel-pad stack-sm">
          <h2>{tx('Dates and details')}</h2>
          <dl className="listing-details">
            {dates.map(([k, label]) => <div key={k}><dt>{tx(label)}</dt><dd>{formatDateTime(t.dates[k])}</dd></div>)}
            {extra.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{String(v)}</dd></div>)}
          </dl>
        </section>
      )}

      <p className="small faint">
        {tx('Listing from India Tenders Register. Confirm dates, fees and EMD on the tender portal before you bid.')}
        {t.url && <> <a href={t.url} target="_blank" rel="noreferrer">{tx('Open the source page')} <ExternalLink aria-hidden="true" className="inline-icon" /></a></>}
      </p>
    </div>
  );
}

function Analyse({ irn, t }) {
  const imp = useImportTender();
  const navigate = useNavigate();
  const can = useCan();
  const { toast } = useToast();
  const q = t.qualification || {};
  const cost = t.read_cost === 0 ? tx('free today') : txCredits(t.read_cost);

  const analyse = () =>
    imp.mutate(irn, {
      onSuccess: (res) => {
        toast(res.status === 'processing' ? tx('Added. Reading the tender documents now.') : tx('Already in your tenders.'));
        navigate(`/tenders/${res.tender_id}/overview`);
      },
      onError: (err) => err.status !== 402 && toast(err.message, 'error'),
    });

  return (
    <section className="panel panel-pad stack-sm">
      <div className="row-between">
        <h2>{tx('Can you bid for this?')}</h2>
        {q.verdict && q.verdict !== 'NEEDS_PROFILE' && (
          <span className="estimate"><span className="estimate-tag">{tx('Free estimate')}</span><VerdictStamp verdict={q.verdict} size="sm" /></span>
        )}
      </div>
      <p className="muted">
        {tx('AI reads every page and lists the eligibility rules, documents to submit and key dates, each with its page number. Then check them against your company papers.')}
      </p>
      <div className="row">
        {t.tender_id ? (
          <Button as={Link} to={`/tenders/${t.tender_id}/overview`} variant="primary" icon={FileSearch}>{tx('Open in My tenders')}</Button>
        ) : !can.edit ? <EditorsOnly /> : (
          <Button variant="primary" icon={FileSearch} loading={imp.isPending} busyLabel={tx('Adding it to your tenders…')} onClick={analyse}>{tx('Analyse with AI')} · {cost}</Button>
        )}
        {can.edit && !t.tender_id && t.documents_unlocked && t.read_cost > 0 && <span className="small muted">{tx('What you paid for the documents is taken off.')}</span>}
        {can.edit && !t.tender_id && !t.documents_unlocked && <span className="small muted">{tx('Includes the document download.')}</span>}
      </div>
    </section>
  );
}

function Documents({ irn, t }) {
  const get = useDownloadTenderFile(irn);
  const { toast } = useToast();
  const docs = t.documents || [];

  const [partial, setPartial] = useState(null);
  const zipName = `${irn}-documents.zip`;

  const download = (docId, filename, acceptPartial) =>
    get.mutate({ docId, filename, partial: acceptPartial }, {
      onSuccess: (res) => res?.status === 'waiting' && toast(res.message),
      onError: (err) => {
        if (err.code === 'partial_documents') setPartial(err.detail);
        else if (err.status !== 402) toast(err.message, 'error');
      },
    });
  const busy = (docId) => get.isPending && get.variables?.docId === docId;

  return (
    <section className="panel" aria-label={tx('Tender documents')}>
      <div className="panel-pad stack-sm">
        <h2>{tx('Documents ({n})', { n: docs.length })}</h2>
        {docs.length === 0 ? (
          <p className="muted">{tx('The portal lists no documents for this tender.')}</p>
        ) : t.documents_analysing ? (
          <p className="muted">{tx('We are reading this tender now. Downloads open when that finishes, at no extra cost.')}</p>
        ) : (
          <div className="row">
            <Button icon={Download} loading={busy(null)} busyLabel={tx('Getting the files…')} disabled={get.isPending} onClick={() => download(null, zipName)}>
              {t.documents_unlocked ? tx('Download all') : `${tx('Download all')} · ${txCredits(t.documents_cost)}`}
            </Button>
            <span className="small muted">
              {t.documents_unlocked ? tx('Paid. Download as often as you like.') : tx('Pay once for every file. Charged only when a file reaches you.')}
            </span>
          </div>
        )}
      </div>
      {docs.map((d) => (
        <div key={d.id} className="check-row">
          <FileText aria-hidden="true" className="inline-icon" />
          <div className="grow">
            <p className="small strong">{d.name}</p>
            <p className="xsmall faint">{[tx(KINDS[d.kind] || 'Document'), size(d.size_bytes)].filter(Boolean).join(' · ')}</p>
          </div>
          {t.documents_unlocked && (
            <Button size="sm" variant="ghost" icon={Download} aria-label={tx('Download {name}', { name: d.name })} loading={busy(d.id)} disabled={get.isPending} onClick={() => download(d.id, d.name)}>
              {tx('Download')}
            </Button>
          )}
        </div>
      ))}
      <Dialog
        open={Boolean(partial)}
        onClose={() => setPartial(null)}
        title={tx('Some files are not available')}
        footer={
          <>
            <Button variant="ghost" onClick={() => setPartial(null)}>{tx('Not now')}</Button>
            <Button variant="primary" onClick={() => { setPartial(null); download(null, zipName, true); }}>
              {tx('Get the available files')} · {txCredits(t.documents_cost)}
            </Button>
          </>
        }
      >
        <p>{partial?.message} {tx('You have not been charged.')}</p>
        <ul>{(partial?.missing || []).map((name) => <li key={name}>{name}</li>)}</ul>
        <p className="small muted">{tx('You can get the missing files from the tender portal, or try them here again later at no extra cost.')}</p>
      </Dialog>
    </section>
  );
}
