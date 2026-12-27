import { createContext, useContext } from 'react';

export const PdfCtx = createContext(() => {});
/** (page, highlight?, docId?): open a file of the tender at a page, optionally highlighting text. Without docId, the main notice. */
export const useOpenPage = () => useContext(PdfCtx);
