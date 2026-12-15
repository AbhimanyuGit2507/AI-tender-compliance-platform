import { useEffect } from 'react';
import { SITE } from './site';

/** Sets the browser tab title ("<page> · BidBharo") and the canonical URL for the current path. */
export function useTitle(title) {
  useEffect(() => {
    document.title = title ? `${title} · BidBharo` : 'BidBharo: check tender eligibility and build bid files';
    const link = document.querySelector('link[rel="canonical"]');
    if (link) link.setAttribute('href', `${SITE.url}${window.location.pathname === '/' ? '/' : window.location.pathname}`);
  }, [title]);
}
