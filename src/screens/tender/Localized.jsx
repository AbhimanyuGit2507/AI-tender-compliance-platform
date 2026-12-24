import { useCallback, useId, useState } from 'react';
import { Languages } from 'lucide-react';
import { Button } from '../../ui';
import { TrCtx, useLocalized } from '../../data/localized';
import { SHOWN_IN } from '../../lib/languages';
import { appLanguage, tx } from '../../lib/i18n';

const KEY = 'bidbharo_results_lang';
const known = (code) => SHOWN_IN.some((l) => l.code === code);

/** The language results are shown in: the last one picked on this device, else the language of the app. */
export function readResultsLanguage() {
  const saved = localStorage.getItem(KEY);
  return known(saved) ? saved : appLanguage();
}

/** Lets the reader pick a language for one tab's results and gives it to everything inside through useTr(). */
export function Localized({ id, part, sig, children }) {
  const [lang, setLang] = useState(readResultsLanguage);
  const field = useId();
  const q = useLocalized(id, part, lang, sig);
  const texts = lang === 'en' ? null : q.data?.texts;
  const tr = useCallback((text) => (texts && Object.hasOwn(texts, text) ? texts[text] : text), [texts]);
  const pick = (code) => { setLang(code); localStorage.setItem(KEY, code); };
  const left = lang === 'en' ? 0 : q.data?.left || 0;

  return (
    <TrCtx.Provider value={tr}>
      <div className="results-lang">
        <Languages aria-hidden="true" />
        <label htmlFor={field} className="small muted">{tx('Show in')}</label>
        <select id={field} className="select stage-select" value={lang} onChange={(e) => pick(e.target.value)}>
          {SHOWN_IN.map((l) => <option key={l.code} value={l.code}>{l.native}</option>)}
        </select>
        <span className="small muted" role="status">
          {lang !== 'en' && (q.isFetching ? tx('Translating…')
            : q.isError ? tx('{message} Shown in English for now.', { message: q.error.message })
              : tx('Translated by AI. Quotes stay in the tender’s own words.'))}
        </span>
        {lang !== 'en' && !q.isFetching && q.isError && <Button size="sm" variant="ghost" onClick={() => q.refetch()}>{tx('Try again')}</Button>}
        {left > 0 && !q.isFetching && <Button size="sm" variant="ghost" onClick={() => q.refetch()}>{tx(left === 1 ? 'Translate {n} more line' : 'Translate {n} more lines', { n: left })}</Button>}
      </div>
      {children}
    </TrCtx.Provider>
  );
}
