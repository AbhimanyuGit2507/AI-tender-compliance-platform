import { CitationChip } from '../CitationChip';
import { tx } from '../../../lib/i18n';

/** Where the tender says it. The page opens only for the main tender file; for other files we name the file. */
export function Source({ cite }) {
  if (!cite?.page) return null;
  if (cite.openable) return <CitationChip page={cite.page} snippet={cite.quote} status="verified" />;
  return <span className="xsmall faint">{[cite.filename, tx('page {page}', { page: cite.page })].filter(Boolean).join(', ')}</span>;
}
