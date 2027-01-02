import { useId, useRef, useState } from 'react';
import { ChevronDown, Download, Eye, FileCheck2, FileText, MoreHorizontal, Pencil, Trash2, Undo2, Upload, X } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Badge, Button, ErrorState, IconButton, Menu, MenuItem, Sheet, Skeleton, useToast } from '../../../ui';
import { useQuery } from '@tanstack/react-query';
import { packKey, useDeletePackFile, useUpdatePack, useUploadPackFile } from '../../../data/bidpack';
import { itemStatus, needsText } from '../../../lib/bidpack';
import { formatDate } from '../../../lib/format';
import { useCan } from '../../../data/platform';
import api from '../../../services/api';
import { BlankForm } from './BlankForm';
import { Source } from './Source';
import { tx } from '../../../lib/i18n';

const ACCEPT = '.pdf,.jpg,.jpeg,.png,.doc,.docx,.xls,.xlsx,.xlsm,.zip,.rar,.dwg,.dwf';

export function UploadButton({ tenderId, itemId, cover, label = tx('Upload signed copy'), variant = 'secondary' }) {
  const ref = useRef(null);
  const upload = useUploadPackFile(tenderId);
  const { toast } = useToast();
  return (
    <>
      <Button size="sm" variant={variant} icon={Upload} loading={upload.isPending} onClick={() => ref.current?.click()}>{label}</Button>
      <input ref={ref} type="file" hidden accept={ACCEPT} aria-label={label}
        onChange={(e) => {
          const file = e.target.files[0];
          e.target.value = '';
          if (file) upload.mutate({ file, itemId, cover }, { onSuccess: () => toast(tx('Added to your bid file')), onError: (err) => toast(err.message, 'error') });
        }} />
    </>
  );
}

/** The paper as it will print. */
export function PreviewSheet({ tenderId, item, onClose }) {
  const q = useQuery({
    queryKey: [...packKey(tenderId), 'preview', item?.id], queryFn: () => api.previewPackItem(tenderId, item.id), enabled: Boolean(item), gcTime: 0, staleTime: 0,
  });
  return (
    <Sheet open={Boolean(item)} onClose={onClose} title={item?.title || ''}>
      <div className="stack">
        {q.isError ? <ErrorState error={q.error} onRetry={q.refetch} /> : !q.data ? <Skeleton h={720} />
          : q.data.pages.map((src, n) => <img key={n} className="pdf-page" src={src} alt={tx('{title}, page {n}', { title: item.title, n: n + 1 })} />)}
        {q.data?.total > q.data?.pages.length && <p className="small muted">{tx('The first {pages} of {total} pages. Download the file to see the rest.', { pages: q.data.pages.length, total: q.data.total })}</p>}
      </div>
    </Sheet>
  );
}

export function PackItem({ tenderId, item, onPreview }) {
  const [open, setOpen] = useState(false);
  const [edit, setEdit] = useState(false);
  const update = useUpdatePack(tenderId);
  const remove = useDeletePackFile(tenderId); // the server lets only owners and admins delete
  const can = useCan();
  const { toast } = useToast();
  const id = useId();
  const st = itemStatus(item);
  const fail = { onError: (e) => toast(e.message, 'error') };
  const download = (format) => api.downloadPackItem(tenderId, item.id, format, `${item.title.replace(/[^\w-]+/g, '_').slice(0, 60)}.${format}`).catch(fail.onError);
  const out = item.state === 'left_out';
  const after = item.state === 'after_award';
  const unsure = item.state === 'check_need';
  const canSign = can.edit && item.has_document && !item.files.length && !item.blank_count && !out && !after && !unsure;

  return (
    <li className="pack-item">
      <button type="button" className="pack-row" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
        <span className="pack-title">{item.title}</span>
        <Badge tone={st.tone}>{st.label}</Badge>
        <ChevronDown aria-hidden="true" />
      </button>
      {open && (
        <div id={id} className="pack-detail">
          {(item.note || item.needs.length > 0) && <p className="small muted">{[needsText(item.needs), item.note].filter(Boolean).join(' ')}</p>}
          {item.source && <p className="small row"><span className="muted">{item.kind === 'form' ? tx('The tender’s own form') : unsure ? tx('The tender says') : tx('Asked in the tender')}</span> <Source cite={item.source} /></p>}

          {unsure && item.source?.quote && <p className="small">“{item.source.quote}”</p>}

          {item.attachments.length > 0 && !item.files.length && (
            <ul className="pack-files">
              {item.attachments.map((a) => (
                <li key={a.id}><FileText aria-hidden="true" /><span>{a.filename}{a.expires_on && <span className="faint"> · {tx('valid until {expires_on}', { expires_on: formatDate(a.expires_on) })}</span>}</span></li>
              ))}
            </ul>
          )}
          {item.files.length > 0 && (
            <ul className="pack-files">
              {item.files.map((f) => (
                <li key={f.id}><FileCheck2 aria-hidden="true" /><span>{f.filename}</span>
                  {can.manage && <IconButton label={tx('Remove {filename}', { filename: f.filename })} icon={X} onClick={() => remove.mutate(f.id, fail)} />}
                </li>
              ))}
            </ul>
          )}

          {can.edit && !out && !after && !unsure && !item.files.length && <BlankForm key={String(edit)} tenderId={tenderId} item={item} all={edit} onSaved={() => setEdit(false)} />}

          <div className="pack-actions">
            {out ? can.edit && (
              <Button size="sm" icon={Undo2} loading={update.isPending} onClick={() => update.mutate({ left_out: { [item.id]: null } }, fail)}>{tx('Put it back')}</Button>
            ) : (
              <>
                {can.edit && unsure && <Button size="sm" loading={update.isPending} onClick={() => update.mutate({ needed: { [item.id]: true } }, fail)}>{tx('It is needed')}</Button>}
                {can.edit && unsure && <Button size="sm" variant="ghost" loading={update.isPending} onClick={() => update.mutate({ left_out: { [item.id]: '' } }, fail)}>{tx('Not needed')}</Button>}
                {item.has_document && <Button size="sm" icon={Eye} onClick={() => onPreview(item)}>{tx('Preview')}</Button>}
                {item.has_document && <Button size="sm" icon={Download} onClick={() => download('docx')}>{tx('Word')}</Button>}
                {can.edit && !after && item.kind !== 'extra' && item.kind !== 'price' && (
                  <UploadButton tenderId={tenderId} itemId={item.id} label={item.files.length ? tx('Add another file') : item.has_document ? tx('Upload signed copy') : tx('Upload')} />
                )}
                {can.edit && item.kind === 'price' && item.state !== 'ready' && <Button as={Link} to={`/tenders/${tenderId}/boq`} size="sm" variant="primary">{tx('Enter your price')}</Button>}
                {item.id === 'emd' && item.state !== 'ready' && <Button as={Link} to="/instruments" size="sm" variant="ghost">{tx('Open EMD tracker')}</Button>}
                {canSign && (
                  <Button size="sm" variant="ghost" icon={item.signed_off ? Undo2 : FileCheck2} loading={update.isPending}
                    onClick={() => update.mutate({ signed_off: { [item.id]: !item.signed_off } }, fail)}>
                    {item.signed_off ? tx('Not signed yet') : tx('I have signed it')}
                  </Button>
                )}
                {item.kind !== 'extra' && (can.edit || item.has_document) && (
                  <Menu label={tx('More for {title}', { title: item.title })} trigger={(p) => <button type="button" className="icon-btn" aria-label={tx('More for {title}', { title: item.title })} {...p}><MoreHorizontal aria-hidden="true" /></button>}>
                    {item.has_document && <MenuItem icon={Download} onClick={() => download('pdf')}>{tx('Download PDF')}</MenuItem>}
                    {can.edit && item.fields.some((f) => !f.blank) && !item.files.length && !after && !unsure && <MenuItem icon={Pencil} onClick={() => setEdit(!edit)}>{edit ? tx('Show only blanks') : tx('Change filled details')}</MenuItem>}
                    {can.edit && !after && !unsure && <MenuItem icon={Trash2} onClick={() => update.mutate({ left_out: { [item.id]: '' } }, fail)}>{tx('Not needed for my bid')}</MenuItem>}
                  </Menu>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </li>
  );
}
