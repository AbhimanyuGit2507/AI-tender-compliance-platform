import { Notice } from '../../ui';
import { tx } from '../../lib/i18n';

const FAILED = ['error', 'rejected_invalid_doc'];

/** What went wrong with some files of this tender. Without it a file that could not be read looks like one with nothing in it. */
export function FileNotes({ t, only }) {
  const noted = (t.documents || []).filter((d) => only(d)).filter((d) => isFailed(d) || (d.status === 'done' && d.processing_error));
  if (!noted.length) return null;
  return (
    <Notice tone={noted.some(isFailed) ? 'fail' : 'warn'}>
      {noted.map((d) => (
        <p key={d.id}><span className="strong">{d.filename}:</span> {d.processing_error || tx('This file could not be read. Upload it again.')}</p>
      ))}
    </Notice>
  );
}

export const isFailed = (d) => FAILED.includes(d.status);
