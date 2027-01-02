import { useState } from 'react';
import { Languages } from 'lucide-react';
import { Button, Dialog, Field, Notice, useToast } from '../../ui';
import { useCredits, useTenderLanguage } from '../../data/hooks';
import { useCan } from '../../data/platform';
import { creditsText } from '../../lib/costState';
import { TENDER_LANGUAGES, languageLabel as label } from '../../lib/languages';
import { tx, txCredits } from '../../lib/i18n';
import { EditorsOnly } from '../shared/ForEditors';


function useAnswer(t) {
  const change = useTenderLanguage(t.id);
  const { toast } = useToast();
  const send = (action, language, done) => change.mutate({ action, language }, {
    onSuccess: (r) => {
      toast(r?.queued ? tx('Reading the tender now.') : tx('Saved'));
      done?.();
    },
    onError: (e) => e.status !== 402 && toast(e.message, 'error'),
  });
  return { send, pending: change.isPending, answer: change.variables?.action };
}

/** The notice is in another language than expected. Nothing is read in it, and nothing charged, before the user says so. */
export function LanguageQuestion({ t }) {
  const { ask, extra_percent: extra } = t.language;
  const can = useCan();
  const { send, pending, answer } = useAnswer(t);
  const credits = useCredits();
  const found = ask.detected;
  const isSwitch = ask.kind === 'switch';
  const costs = credits.data?.languageCosts;
  const balance = credits.data?.balance;
  return (
    <section className="panel panel-pad mb-4" aria-labelledby="language-question">
      <h2 id="language-question">{isSwitch ? tx('This tender looks like {name}, not {name2}', { name: tx(found.name), name2: tx(ask.chosen.name) }) : tx('This tender is in {label}', { label: label(found) })}</h2>
      <div className="stack mt-3">
        {isSwitch ? (
          <p>{tx('You chose {name}, but the notice is written in {label}. Switch to {name2}? You already paid for language support, so switching costs nothing.', { name: tx(ask.chosen.name), label: label(found), name2: tx(found.name) })}</p>
        ) : (
          <>
            <p>
              {tx('Turn on {name} support? We then read the notice in {name}, check its amounts and dates in its own words, and show the results in the language you choose. It works for scans and old fonts too.', { name: tx(found.name) })}
            </p>
            <p className="muted">
              {costs
                ? tx('It costs {credits} now, and {extra}% more for the later steps: {eligibility} credits to check eligibility and {bid_file} for the bid file.', { credits: creditsText(ask.credits), extra, eligibility: costs.eligibility, bid_file: costs.bid_file })
                : tx('It costs {credits} now.', { credits: creditsText(ask.credits) })}{' '}
              {tx('Without it, the usual price stays and we read what we can, but amounts and clauses in {name} may be missed.', { name: tx(found.name) })}
            </p>
          </>
        )}
        {!can.edit ? <EditorsOnly /> : <div className="row">
          <Button variant="primary" icon={Languages} cost={{ credits: ask.credits }} loading={pending && answer !== 'decline'} disabled={pending} onClick={() => send(isSwitch ? 'switch' : 'add', found.code)}>
            {isSwitch ? tx('Switch to {name}', { name: tx(found.name) }) : tx('Read in {name}', { name: tx(found.name) })}
          </Button>
          <Button loading={pending && answer === 'decline'} disabled={pending} onClick={() => send('decline')}>
            {isSwitch ? tx('Keep {name}', { name: tx(ask.chosen.name) }) : tx('Continue without it')}
          </Button>
          {!isSwitch && typeof balance === 'number' && <span className="small muted">{tx('You have {count}.', { count: txCredits(balance) })}</span>}
        </div>}
      </div>
    </section>
  );
}

/** What was decided about the language, in one line, with a way to change it. Nothing for an ordinary tender. */
export function LanguageLine({ t, onChange }) {
  const l = t.language;
  const can = useCan();
  if (!l || l.ask || (l.support && !l.given_back)) return null;
  const change = can.edit && <Button size="sm" onClick={onChange}>{tx('Choose language')}</Button>;
  if (l.failed) {
    return <Notice tone="warn" className="mb-4" action={change}>{tx('We couldn’t read this tender again in its language, so the earlier reading stays.')}{l.given_back > 0 && tx(' {count} came back to you.', { count: txCredits(l.given_back) })}</Notice>;
  }
  if (l.given_back > 0) {
    return <Notice className="mb-4">{tx('This tender is in English, so it was read as usual. {count} for language support came back to you.', { count: txCredits(l.given_back) })}</Notice>;
  }
  if (l.declined && l.detected) {
    return <Notice tone="warn" className="mb-4" action={change}>{tx('This notice is in {name} and was read without language support. Check its amounts and dates against the document.', { name: tx(l.detected.name) })}</Notice>;
  }
  return null;
}

/** Read a tender in a language the user picks, at any time. */
export function LanguageDialog({ t, open, onClose }) {
  const { send, pending } = useAnswer(t);
  const l = t.language;
  const now = l?.support ? l.read_as?.code : null;
  const [picked, setCode] = useState(null);
  const code = picked ?? now ?? l?.detected?.code ?? '';
  const valid = TENDER_LANGUAGES.some((x) => x.code === code);
  const price = useCredits().data?.languageCosts?.language ?? 3;
  const cost = l?.support ? 0 : price;
  const stuck = l?.support && !l.can_switch;
  return (
    <Dialog
      open={open}
      onClose={onClose}
      title={tx('Language of the notice')}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>{tx('Cancel')}</Button>
          <Button variant="primary" cost={{ credits: cost }} loading={pending} disabled={!valid || code === now || stuck} onClick={() => send(l?.support ? 'switch' : 'add', code, onClose)}>
            {tx('Read again')}
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label={tx('The notice is written in')}>
          {(p) => (
            <select className="select" value={valid ? code : ''} onChange={(e) => setCode(e.target.value)} {...p}>
              <option value="" disabled>{tx('Choose a language')}</option>
              {TENDER_LANGUAGES.map((x) => <option key={x.code} value={x.code}>{label(x)}</option>)}
            </select>
          )}
        </Field>
        {stuck
          ? <Notice tone="warn">{tx('The language of this tender was changed too often. Upload it again to choose another one.')}</Notice>
          : (
            <p className="small muted">
              {tx('The files are read again from the start, which replaces the results shown now.')}{' '}
              {l?.support ? tx('Changing the language costs nothing.') : tx('Language support costs {count}, and 20% more for eligibility and the bid file if you have not paid for them yet. It comes back if the reading fails.', { count: creditsText(cost) })}
            </p>
          )}
      </div>
    </Dialog>
  );
}
