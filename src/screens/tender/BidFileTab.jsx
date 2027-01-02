import { useState } from 'react';
import { Download, FileStack, RefreshCw } from 'lucide-react';
import { Button, ErrorState, Meter, Notice, SkeletonList, Working, useToast } from '../../ui';
import { useCompileBid, useGeneratedDocs, useMaking } from '../../data/hooks';
import { useCan } from '../../data/platform';
import { useBidPack, useUpdatePack } from '../../data/bidpack';
import { formatStamp } from '../../lib/format';
import { LETTER_LANGUAGES } from '../../lib/languages';
import { NOT_IN_FILE } from '../../lib/bidpack';
import { costState } from '../../lib/costState';
import { bidFileLabel } from '../../lib/waiting';
import api from '../../services/api';
import { EditorsOnly } from '../shared/ForEditors';
import { Paywall } from './Paywall';
import { PackItem, PreviewSheet, UploadButton } from './bidfile/PackItem';
import { LinesPanel } from './bidfile/LinesPanel';
import { ShieldPanel } from './bidfile/ShieldPanel';
import { Source } from './bidfile/Source';
import { tx, txCount } from '../../lib/i18n';
import './bidfile/bidfile.css';

const fileName = (t) => `Bid_file_${(t.refNo || t.title).slice(0, 40).replace(/[^\w-]+/g, '_')}`;

export function BidFileTab({ t }) {
  const unlocked = t.unlocked.includes('bid_file');
  const compile = useCompileBid(t.id);
  const pack = useBidPack(t.id, unlocked);
  const { running, live } = useMaking(t.id, 'bid_file');
  const can = useCan();
  const working = { kind: 'bid_file', label: bidFileLabel(live), progress: live };
  const { toast } = useToast();
  const make = (withoutPapers) => compile.mutateAsync(withoutPapers).then((r) => toast(
    r?.drafts_failed ? tx('Bid file made. One written section could not be drafted. Update it again in a few minutes, free.') : tx('Bid file made'), r?.drafts_failed ? 'info' : 'success',
  ));

  if (!unlocked) {
    return (
      <div className="stack">
        {!t.unlocked.includes('eligibility') && !t.noConditions && (
          <Notice tone="info">{tx('Check eligibility first, so you don’t prepare a bid you can’t submit.')}</Notice>
        )}
        <Paywall
          costs={t.costs}
          title={tx('Make your bid file')}
          icon={FileStack}
          points={[
            tx('The tender’s own forms, filled from your confirmed company details. What we don’t know stays a marked blank.'),
            tx('Covering letter and declarations where the tender gives no form, on your letterhead, in Word and PDF.'),
            tx('One folder per cover with your company papers inside, and a check for the mistakes that get bids rejected.'),
          ]}
          costKey="bid_file"
          label={tx('Make bid file')}
          anyway={tx('Make it anyway')}
          pending={running}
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
          <h2>{tx('Make your bid file')}</h2>
          <p className="muted">{tx('You have already paid for this tender’s bid file. Make it in the new layout: one checklist per cover, with every blank marked.')}</p>
          {!can.edit ? <EditorsOnly /> : <p className="mt-4"><Button variant="primary" icon={FileStack} cost={costState('bid_file', { unlocked: t.unlocked })} loading={running} busyLabel={tx('Making bid file…')} onClick={onMake}>{tx('Make bid file')}</Button></p>}
          {running && <div className="mt-4"><Working {...working} /></div>}
        </section>
        <EarlierVersions t={t} />
      </div>
    );
  }
  return <Pack t={t} pack={pack.data} onMake={onMake} making={running} working={working} />;
}

function Pack({ t, pack, onMake, making, working }) {
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(null);
  const { toast } = useToast();
  const update = useUpdatePack(t.id);
  const can = useCan();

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
      {making && <section className="panel panel-pad"><Working {...working} note={tx('Your answers and uploads stay.')} /></section>}
      {pack.stale.length > 0 && !making && (
        <Notice tone="warn" action={can.edit && <Button size="sm" loading={making} onClick={onMake}>{tx('Update free')}</Button>}>
          {tx('{join}. Update the bid file so it matches. Your answers and uploads stay.', { join: pack.stale.join('. ') })}
        </Notice>
      )}

      <section className="panel panel-pad pack-top" aria-label={tx('Bid file')}>
        <div className="pack-progress">
          <p className="strong">{tx('{ready_count} of {count} ready', { ready_count: pack.ready_count, count: txCount(pack.total_count, 'paper') })}{pack.blank_count > 0 && <span className="muted"> · {tx('{count} to fill', { count: txCount(pack.blank_count, 'blank') })}</span>}</p>
          <Meter value={(pack.ready_count / Math.max(pack.total_count, 1)) * 100} label={tx('Papers ready')} />
          <p className="xsmall faint">{tx('Made {compiled_at}. Read, sign and stamp every paper before you upload it to the portal.', { compiled_at: formatStamp(pack.compiled_at) })}</p>
        </div>
        <div className="pack-buttons">
          <Button variant="primary" icon={Download} loading={busy === 'zip'} busyLabel={tx('Packing the files…')} onClick={() => download('zip', { format: 'zip' }, `${fileName(t)}.zip`)}>{tx('Download bid file')}</Button>
          {can.edit && <Button icon={RefreshCw} loading={making} busyLabel={tx('Updating…')} onClick={onMake}>{tx('Update free')}</Button>}
        </div>
        <div className="pack-options">
          <label className="check"><input type="checkbox" checked={pack.options.jv} disabled={!can.edit || update.isPending} onChange={(e) => setOption('jv', e.target.checked)} />{tx('We bid as a joint venture')}</label>
          <label className="check"><input type="checkbox" checked={pack.options.mse_claim} disabled={!can.edit || update.isPending} onChange={(e) => setOption('mse_claim', e.target.checked)} />{tx('We claim the MSE fee and EMD exemption')}</label>
          <label className="check" title={tx('Covering letter and our declarations. The tender’s own forms keep their words.')}>
            {tx('Our letters in')}
            <select className="select stage-select" value={pack.options.letter_language || 'en'} disabled={!can.edit || update.isPending} onChange={(e) => setOption('letter_language', e.target.value)}>
              {LETTER_LANGUAGES.map((l) => <option key={l.code} value={l.code}>{l.native}</option>)}
            </select>
          </label>
        </div>
      </section>

      {pack.tender_readable === false && <Notice tone="warn">{tx('We could not read this tender’s text, so we could not find its forms. Add a clearer copy and update the bid file.')}</Notice>}

      <ShieldPanel tenderId={t.id} pack={pack} />
      <LinesPanel tenderId={t.id} pack={pack} />

      {pack.covers.map((c, n) => {
        const items = pack.items.filter((x) => x.cover === c.no);
        const live = items.filter((x) => !NOT_IN_FILE.includes(x.state));
        const done = live.every((x) => x.state === 'ready');
        const filled = live.some((x) => x.has_document || x.files.length || x.attachments.some((a) => a.has_file));
        return (
          <section key={c.no} className="panel" aria-label={tx('Cover {no}: {name}', { no: c.no, name: c.name })}>
            <div className="panel-head pack-cover">
              <div>
                <h2>{tx('Cover {no}: {name}', { no: c.no, name: c.name })}</h2>
                <p className="xsmall muted row">{tx('{done} of {live} ready', { done: live.filter((x) => x.state === 'ready').length, live: live.length })}{n === 0 && pack.covers_source && <Source cite={pack.covers_source} />}</p>
              </div>
              <Button size="sm" icon={Download} loading={busy === c.no} busyLabel={tx('Making PDF…')} disabled={!filled} onClick={() => download(c.no, { format: 'pdf', cover: c.no }, `${fileName(t)}_${c.folder}${done ? '' : '_NOT_COMPLETE'}.pdf`)}>{tx('One PDF')}</Button>
            </div>
            {items.length === 0 ? <p className="panel-body small muted">{tx('Nothing found for this cover. Add what the portal asks for.')}</p>
              : <ul className="pack-list">{items.map((x) => <PackItem key={x.id} tenderId={t.id} item={x} onPreview={setPreview} />)}</ul>}
            {can.edit && <div className="pack-add"><UploadButton tenderId={t.id} cover={c.no} label={tx('Add another paper')} variant="ghost" /></div>}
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
      <summary>{tx('Earlier versions in Word ({list})', { list: list.length })}</summary>
      <ul className="pack-files">
        {list.map((d) => (
          <li key={d.id}>
            <span>{tx('Version {version_num}', { version_num: d.version_num })} <span className="faint">· {formatStamp(d.created_at)}</span></span>
            <Button size="sm" variant="ghost" icon={Download} onClick={() => api.downloadDocxFile(t.id, d.id, `${fileName(t)}_v${d.version_num}.docx`).catch((e) => toast(e.message, 'error'))}>{tx('Download')}</Button>
          </li>
        ))}
      </ul>
    </details>
  );
}
