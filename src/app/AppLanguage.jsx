import { Fragment, use, useEffect, useSyncExternalStore } from 'react';
import { useLocation } from 'react-router-dom';
import { appLanguage, loadTexts, onAppLanguage, speak } from '../lib/i18n';

// The signed-in screens. Public pages stay in English.
const SCREENS = new Set(['today', 'find', 'tenders', 'company', 'instruments', 'alerts', 'intel', 'desk', 'invite', 'billing', 'settings', 'admin']);

/** Sets the language before anything inside is drawn, and draws it anew when the language changes. */
export function AppLanguage({ children }) {
  const { pathname } = useLocation();
  const chosen = useSyncExternalStore(onAppLanguage, appLanguage);
  const code = SCREENS.has(pathname.split('/')[1]) ? chosen : 'en';
  const texts = code === 'en' ? null : use(loadTexts(code));
  speak(texts);
  useEffect(() => { document.documentElement.lang = texts ? code : 'en'; }, [code, texts]);
  return <Fragment key={texts ? code : 'en'}>{children}</Fragment>;
}
