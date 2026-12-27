import { useEffect, useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { Button, ErrorState, Sheet, Skeleton } from '../../ui';
import api from '../../services/api';
import { tx } from '../../lib/i18n';

/** Load one tender page as an image, with the cited text highlighted. */
export function usePageImage(tenderId, page, highlight, enabled = true, docId) {
  const [attempt, setAttempt] = useState(0);
  const key = `${tenderId}|${page}|${highlight || ''}|${docId || ''}|${attempt}`;
  const [result, setResult] = useState({ key: null, url: null, error: null });
  const img = result.key === key ? { ...result, loading: false } : { url: null, error: null, loading: true };

  useEffect(() => {
    if (!enabled) return undefined;
    let url = null;
    let cancelled = false;
    api
      .fetchPageImage(tenderId, page, { highlightText: highlight, docId })
      .then((u) => {
        url = u;
        if (!cancelled) setResult({ key, url: u, error: null });
      })
      .catch((error) => !cancelled && setResult({ key, url: null, error }));
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [enabled, key, tenderId, page, highlight, docId]);

  return { img, retry: () => setAttempt((n) => n + 1) };
}

/** Side sheet that shows one tender page as an image, with the cited text highlighted. */
export function PdfSheet({ tenderId, pageCount: mainCount, documents = [], state, onClose, onPage }) {
  const open = Boolean(state);
  const page = state?.page || 1;
  const highlight = state?.highlight;
  const doc = state?.docId && documents.find((d) => d.id === state.docId);
  const pageCount = doc ? doc.page_count : mainCount;
  const { img, retry } = usePageImage(tenderId, page, highlight, open, state?.docId);

  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      if (e.target.closest('input, textarea, select')) return;
      if (e.key === 'ArrowRight' && (!pageCount || page < pageCount)) onPage(page + 1);
      if (e.key === 'ArrowLeft' && page > 1) onPage(page - 1);
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [open, page, pageCount, onPage]);

  return (
    <Sheet open={open} onClose={onClose} title={pageCount ? tx('Page {page} of {total}', { page, total: pageCount }) : tx('Page {page}', { page })}>
      <div className="stack">
        {doc && documents.length > 1 && <p className="small muted">{doc.filename}</p>}
        <div className="pdf-nav">
          <Button size="sm" icon={ChevronLeft} disabled={page <= 1} onClick={() => onPage(page - 1)}>{tx('Previous')}</Button>
          {highlight && <span className="small muted">{tx('Cited text is highlighted')}</span>}
          <Button size="sm" disabled={Boolean(pageCount) && page >= pageCount} onClick={() => onPage(page + 1)}>
            {tx('Next')} <ChevronRight aria-hidden="true" />
          </Button>
        </div>
        {img.loading && <Skeleton h={720} />}
        {img.error && <ErrorState title={tx('This page didn’t load.')} error={img.error} onRetry={retry} />}
        {img.url && <img className="pdf-page" src={img.url} alt={tx('Tender page {page}', { page })} />}
      </div>
    </Sheet>
  );
}
