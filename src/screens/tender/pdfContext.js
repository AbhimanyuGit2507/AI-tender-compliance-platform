import { createContext, useContext } from 'react';

export const PdfCtx = createContext(() => {});
/** Open the tender PDF at a page, optionally highlighting text. */
export const useOpenPage = () => useContext(PdfCtx);
