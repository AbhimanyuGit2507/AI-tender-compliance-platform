import { CitationChip } from '../CitationChip';
import { tx } from '../../../lib/i18n';

/** Where the tender says it. Pages open from PDF files; for other files we name the file. */
export function Source({ cite }) {
  if (!cite?.page) return null;
  const pdf = cite.doc_id && /\.pdf$/i.test(cite.filename || '');
  if (cite.openable || pdf) return <CitationChip page={cite.page} snippet={cite.quote} status="verified" docId={cite.doc_id} />;
  return <span className="xsmall faint">{[cite.filename, tx('page {page}', { page: cite.page })].filter(Boolean).join(', ')}</span>;
}
