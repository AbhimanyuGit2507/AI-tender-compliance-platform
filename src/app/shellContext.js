import { createContext, useContext } from 'react';

export const ShellCtx = createContext({ openAddTender: () => {} });
/** Shell actions available to every signed-in page. */
export const useShell = () => useContext(ShellCtx);
