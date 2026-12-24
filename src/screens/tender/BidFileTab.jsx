import { useState } from 'react';
import { Download, FileStack, RefreshCw } from 'lucide-react';
import { Button, ErrorState, Meter, Notice, SkeletonList, Working, useToast } from '../../ui';
import { useCompileBid, useGeneratedDocs, useWork } from '../../data/hooks';
import { useBidPack, useUpdatePack } from '../../data/bidpack';
import { formatStamp, pluralize } from '../../lib/format';
import { LETTER_LANGUAGES } from '../../lib/languages';
import { NOT_IN_FILE } from '../../lib/bidpack';
import { costState } from '../../lib/costState';
import { bidFileLabel } from '../../lib/waiting';
import api from '../../services/api';
import { Paywall } from './Paywall';
import { PackItem, PreviewSheet, UploadButton } from './bidfile/PackItem';
import { LinesPanel } from './bidfile/LinesPanel';
import { ShieldPanel } from './bidfile/ShieldPanel';
import { Source } from './bidfile/Source';
import './bidfile/bidfile.css';

const fileName = (t) => `Bid_file_${(t.refNo || t.title).slice(0, 40).replace(/[^\w-]+/g, '_')}`;

export function BidFileTab({ t }) {
  const unlocked = t.unlocked.includes('bid_file');
  const compile = useCompileBid(t.id);
  const pack = useBidPack(t.id, unlocked);
  const live = useWork(t.id, compile.isPending).data?.bid_file;
  const working = { kind: 'bid_file', label: bidFileLabel(live), progress: live };
  const { toast } = useToast();
  const make = () => compile.mutateAsync().then((r) => toast(
    r?.drafts_failed ? 'Bid file made. One written section could not be drafted. Update it again in a few minutes, free.' : 'Bid file made', r?.drafts_failed ? 'info' : 'success',
  ));

  if (!unlocked) {
    return (
      <div className="stack">
        {!t.unlocked.includes('eligibility') && (
          <Notice tone="info">Check eligibility first, so you don’t prepare a bid you can’t submit.</Notice>
        )}
        <Paywall
          costs={t.costs}
          title="Make your bid file"
          icon={FileStack}
          points={[
            'The tender’s own forms, filled from your confirmed company details. What we don’t know stays a marked blank.',
            'Covering letter and declarations where the tender gives no form, on your letterhead, in Word and PDF.',
            'One folder per cover with your company papers inside, and a check for the mistakes that get bids rejected.',
          ]}
          costKey="bid_file"
          label="Make bid file"
          pending={compile.isPending}
          working={working}
          action={make}
        />
      </div>
    );
  }

  if (pack.isLoading) return <SkeletonList rows={4} />;
  if (pack.isError) return <ErrorState error={pack.error} onRetry={pack.refetch} />;
  const onMake = () => make().catch((e) => e.status !== 402 && toast(e.message, 'error'));

  if (!pack.data.compiled) {
    return (
      <div className="stack">
        <section className="panel panel-pad paywall">
          <h2>Make your bid file</h2>
          <p className="muted">You have already paid for this tender’s bid file. Make it in the new layout: one checklist per cover, with every blank marked.</p>
          <p className="mt-4"><Button variant="primary" icon={FileStack} cost={costState('bid_file', { unlocked: t.unlocked })} loading={compile.isPending} busyLabel="Making bid file…" onClick={onMake}>Make bid file</Button></p>
          {compile.isPending && <div className="mt-4"><Working {...working} /></div>}
        </section>
        <EarlierVersions t={t} />
      </div>
    );
  }
  return <Pack t={t} pack={pack.data} onMake={onMake} making={compile.isPending} working={working} />;
}

function Pack({ t, pack, onMake, making, working }) {
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(null);
  const { toast } = useToast();
  const update = useUpdatePack(t.id);

  const download = async (what, opts, name) => {
    setBusy(what);
    try {
      await api.downloadPack(t.id, opts, name);
    } catch (e) {
      toast(e.message, 'error');
    } finally {
      setBusy(null);
    }
  };
  const setOption = (key, on) => update.mutate({ [key]: on }, { onError: (e) => toast(e.message, 'error') });

  return (
    <div className="stack">
      {making && <section className="panel panel-pad"><Working {...working} note="Your answers and uploads stay." /></section>}
      {pack.stale.length > 0 && !making && (
        <Notice tone="warn" action={<Button size="sm" loading={making} onClick={onMake}>Update free</Button>}>
          {pack.stale.join('. ')}. Update the bid file so it matches. Your answers and uploads stay.
        </Notice>
      )}

      <section className="panel panel-pad pack-top" aria-label="Bid file">
        <div className="pack-progress">
          <p className="strong">{pack.ready_count} of {pluralize(pack.total_count, 'paper')} ready{pack.blank_count > 0 && <span className="muted"> · {pluralize(pack.blank_count, 'blank')} to fill</span>}</p>
          <Meter value={(pack.ready_count / Math.max(pack.total_count, 1)) * 100} label="Papers ready" />
          <p className="xsmall faint">Made {formatStamp(pack.compiled_at)}. Read, sign and stamp every paper before you upload it to the portal.</p>
        </div>
        <div className="pack-buttons">
          <Button variant="primary" icon={Download} loading={busy === 'zip'} busyLabel="Packing the files…" onClick={() => download('zip', { format: 'zip' }, `${fileName(t)}.zip`)}>Download bid file</Button>
          <Button icon={RefreshCw} loading={making} busyLabel="Updating…" onClick={onMake}>Update free</Button>
        </div>
        <div className="pack-options">
          <label className="check"><input type="checkbox" checked={pack.options.jv} disabled={update.isPending} onChange={(e) => setOption('jv', e.target.checked)} />We bid as a joint venture</label>
          <label className="check"><input type="checkbox" checked={pack.options.mse_claim} disabled={update.isPending} onChange={(e) => setOption('mse_claim', e.target.checked)} />We claim the MSE fee and EMD exemption</label>
          <label className="check" title="Covering letter and our declarations. The tender’s own forms keep their words.">
            Our letters in
            <select className="select stage-select" value={pack.options.letter_language || 'en'} disabled={update.isPending} onChange={(e) => setOption('letter_language', e.target.value)}>
              {LETTER_LANGUAGES.map((l) => <option key={l.code} value={l.code}>{l.native}</option>)}
            </select>
          </label>
        </div>
      </section>

      {pack.tender_readable === false && <Notice tone="warn">We could not read this tender’s text, so we could not find its forms. Add a clearer copy and update the bid file.</Notice>}

      <ShieldPanel tenderId={t.id} pack={pack} />
      <LinesPanel tenderId={t.id} pack={pack} />

      {pack.covers.map((c, n) => {
        const items = pack.items.filter((x) => x.cover === c.no);
        const live = items.filter((x) => !NOT_IN_FILE.includes(x.state));
        const done = live.every((x) => x.state === 'ready');
        const filled = live.some((x) => x.has_document || x.files.length || x.attachments.some((a) => a.has_file));
        return (
          <section key={c.no} className="panel" aria-label={`Cover ${c.no}: ${c.name}`}>
            <div className="panel-head pack-cover">
              <div>
                <h2>Cover {c.no}: {c.name}</h2>
                <p className="xsmall muted row">{live.filter((x) => x.state === 'ready').length} of {live.length} ready{n === 0 && pack.covers_source && <Source cite={pack.covers_source} />}</p>
              </div>
              <Button size="sm" icon={Download} loading={busy === c.no} busyLabel="Making PDF…" disabled={!filled} onClick={() => download(c.no, { format: 'pdf', cover: c.no }, `${fileName(t)}_${c.folder}${done ? '' : '_NOT_COMPLETE'}.pdf`)}>One PDF</Button>
            </div>
            {items.length === 0 ? <p className="panel-body small muted">Nothing found for this cover. Add what the portal asks for.</p>
              : <ul className="pack-list">{items.map((x) => <PackItem key={x.id} tenderId={t.id} item={x} onPreview={setPreview} />)}</ul>}
            <div className="pack-add"><UploadButton tenderId={t.id} cover={c.no} label="Add another paper" variant="ghost" /></div>
          </section>
        );
      })}

      <EarlierVersions t={t} />
      <PreviewSheet tenderId={t.id} item={preview} onClose={() => setPreview(null)} />
    </div>
  );
}

function EarlierVersions({ t }) {
  const docs = useGeneratedDocs(t.id);
  const { toast } = useToast();
  const list = docs.data || [];
  if (list.length < 1) return null;
  return (
    <details className="panel pack-old">
      <summary>Earlier versions in Word ({list.length})</summary>
      <ul className="pack-files">
        {list.map((d) => (
          <li key={d.id}>
            <span>Version {d.version_num} <span className="faint">· {formatStamp(d.created_at)}</span></span>
            <Button size="sm" variant="ghost" icon={Download} onClick={() => api.downloadDocxFile(t.id, d.id, `${fileName(t)}_v${d.version_num}.docx`).catch((e) => toast(e.message, 'error'))}>Download</Button>
          </li>
        ))}
      </ul>
    </details>
  );
}
