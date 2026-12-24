import { useState } from 'react';
import { Languages } from 'lucide-react';
import { Button, Dialog, Field, Notice, useToast } from '../../ui';
import { useCredits, useTenderLanguage } from '../../data/hooks';
import { formatCredits } from '../../lib/format';
import { creditsText } from '../../lib/costState';
import { TENDER_LANGUAGES } from '../../lib/languages';

const label = (l) => (l.native && l.native !== l.name ? `${l.name} (${l.native})` : l.name);

function useAnswer(t) {
  const change = useTenderLanguage(t.id);
  const { toast } = useToast();
  const send = (action, language, done) => change.mutate({ action, language }, {
    onSuccess: (r) => {
      toast(r?.queued ? 'Reading the tender now.' : 'Saved');
      done?.();
    },
    onError: (e) => e.status !== 402 && toast(e.message, 'error'),
  });
  return { send, pending: change.isPending, answer: change.variables?.action };
}

/** The notice is in another language than expected. Nothing is read in it, and nothing charged, before the user says so. */
export function LanguageQuestion({ t }) {
  const { ask, extra_percent: extra } = t.language;
  const { send, pending, answer } = useAnswer(t);
  const credits = useCredits();
  const found = ask.detected;
  const isSwitch = ask.kind === 'switch';
  const costs = credits.data?.languageCosts;
  const balance = credits.data?.balance;
  return (
    <section className="panel panel-pad mb-4" aria-labelledby="language-question">
      <h2 id="language-question">{isSwitch ? `This tender looks like ${found.name}, not ${ask.chosen.name}` : `This tender is in ${label(found)}`}</h2>
      <div className="stack mt-3">
        {isSwitch ? (
          <p>You chose {ask.chosen.name}, but the notice is written in {label(found)}. Switch to {found.name}? You already paid for language support, so switching costs nothing.</p>
        ) : (
          <>
            <p>
              Turn on {found.name} support? We then read the notice in {found.name}, check its amounts and dates in its own words,
              and explain the results in English. It works for scans and old fonts too.
            </p>
            <p className="muted">
              It costs {creditsText(ask.credits)} now{costs ? `, and ${extra}% more for the later steps: ${costs.eligibility} credits to check eligibility and ${costs.bid_file} for the bid file` : ''}.
              Without it, the usual price stays and we read what we can, but amounts and clauses in {found.name} may be missed.
            </p>
          </>
        )}
        <div className="row">
          <Button variant="primary" icon={Languages} cost={{ credits: ask.credits }} loading={pending && answer !== 'decline'} disabled={pending} onClick={() => send(isSwitch ? 'switch' : 'add', found.code)}>
            {isSwitch ? `Switch to ${found.name}` : `Read in ${found.name}`}
          </Button>
          <Button loading={pending && answer === 'decline'} disabled={pending} onClick={() => send('decline')}>
            {isSwitch ? `Keep ${ask.chosen.name}` : 'Continue without it'}
          </Button>
          {!isSwitch && typeof balance === 'number' && <span className="small muted">You have {formatCredits(balance)}.</span>}
        </div>
      </div>
    </section>
  );
}

/** What was decided about the language, in one line, with a way to change it. Nothing for an ordinary tender. */
export function LanguageLine({ t, onChange }) {
  const l = t.language;
  if (!l || l.ask || (l.support && !l.given_back)) return null;
  const change = <Button size="sm" onClick={onChange}>Choose language</Button>;
  if (l.failed) {
    return <Notice tone="warn" className="mb-4" action={change}>We couldn’t read this tender again in its language, so the earlier reading stays.{l.given_back > 0 && ` ${formatCredits(l.given_back)} came back to you.`}</Notice>;
  }
  if (l.given_back > 0) {
    return <Notice className="mb-4">This tender is in English, so it was read as usual. {formatCredits(l.given_back)} for language support came back to you.</Notice>;
  }
  if (l.declined && l.detected) {
    return <Notice tone="warn" className="mb-4" action={change}>This notice is in {l.detected.name} and was read without language support. Check its amounts and dates against the document.</Notice>;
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
      title="Language of the notice"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" cost={{ credits: cost }} loading={pending} disabled={!valid || code === now || stuck} onClick={() => send(l?.support ? 'switch' : 'add', code, onClose)}>
            Read again
          </Button>
        </>
      }
    >
      <div className="stack">
        <Field label="The notice is written in">
          {(p) => (
            <select className="select" value={valid ? code : ''} onChange={(e) => setCode(e.target.value)} {...p}>
              <option value="" disabled>Choose a language</option>
              {TENDER_LANGUAGES.map((x) => <option key={x.code} value={x.code}>{label(x)}</option>)}
            </select>
          )}
        </Field>
        {stuck
          ? <Notice tone="warn">The language of this tender was changed too often. Upload it again to choose another one.</Notice>
          : (
            <p className="small muted">
              The files are read again from the start, which replaces the results shown now.{' '}
              {l?.support ? 'Changing the language costs nothing.' : `Language support costs ${creditsText(cost)}, and 20% more for eligibility and the bid file if you have not paid for them yet. It comes back if the reading fails.`}
            </p>
          )}
      </div>
    </Dialog>
  );
}
