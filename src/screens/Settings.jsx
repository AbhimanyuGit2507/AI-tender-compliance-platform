import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { LogOut } from 'lucide-react';
import { Button, ErrorState, Field, Notice, SkeletonList, useToast } from '../ui';
import { useEmailPrefs, useUpdateEmailPrefs } from '../data/company';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import { useTitle } from '../lib/useTitle';
import { APP_LANGUAGES, appLanguage, isSpeaking, onAppLanguage, setAppLanguage, tx } from '../lib/i18n';
import api from '../services/api';
import { Team } from './settings/Team';

const PREF_LABEL = {
  tender_alerts_opt_in: {
    label: 'Tender alerts and deadline reminders',
    hint: 'New matching tenders and reminders before your tenders close.',
  },
  weekly_summary_opt_in: {
    label: 'Weekly summary',
    hint: 'Every Monday: tenders closing soon, EMD not back and papers expiring. For owners and admins.',
  },
  newsletter_opt_in: {
    label: 'Newsletter',
    hint: 'Occasional notes on procurement rules and portal changes.',
  },
  marketing_opt_in: {
    label: 'Product news and offers',
    hint: 'New features and credit pack offers.',
  },
};

const THEMES = [
  { value: 'light', label: 'Light' },
  { value: 'dark', label: 'Dark' },
  { value: 'auto', label: 'Match system' },
];

function prefLabel(key) {
  if (PREF_LABEL[key]) return PREF_LABEL[key];
  const t = key.replace(/_opt_in$/, '').replace(/_/g, ' ');
  return { label: t.charAt(0).toUpperCase() + t.slice(1), hint: null };
}

function Profile({ user, refreshUser }) {
  const initial = user?.display_name || '';
  const [name, setName] = useState(initial);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const { toast } = useToast();
  const dirty = name.trim() !== initial && name.trim().length > 0;

  const onSubmit = async (e) => {
    e.preventDefault();
    if (!dirty) return;
    setSaving(true);
    setError(null);
    try {
      await api.updateProfile({ display_name: name.trim() });
      await refreshUser?.();
      toast('Saved');
    } catch (err) {
      setError(err?.message || 'The server didn’t respond.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="panel" aria-labelledby="st-profile">
      <div className="panel-head"><h2 id="st-profile">Profile</h2></div>
      <form className="panel-body stack" onSubmit={onSubmit} noValidate>
        <Field label="Your name" hint="Shown on your account. Bid forms use the signatory name from Company.">
          {(p) => <input className="input" value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" maxLength={255} {...p} />}
        </Field>
        <Field label="Email" hint="You sign in with this email. It can’t be changed here.">
          {(p) => <input className="input" value={user?.email || ''} readOnly {...p} />}
        </Field>
        {error && <Notice tone="fail">Your name wasn’t saved: {error} Try again.</Notice>}
        <div className="row">
          <Button type="submit" variant="primary" disabled={!dirty} loading={saving}>Save name</Button>
        </div>
      </form>
    </section>
  );
}

function EmailPrefs() {
  const q = useEmailPrefs();
  const update = useUpdateEmailPrefs();
  const { toast } = useToast();

  let body;
  if (q.isLoading) body = <SkeletonList rows={3} h={40} />;
  else if (q.isError) body = <ErrorState title="Your email settings didn’t load." error={q.error} onRetry={q.refetch} />;
  else {
    const data = q.data || {};
    const keys = Object.keys(data).filter((k) => k.endsWith('_opt_in') && typeof data[k] === 'boolean');
    const order = Object.keys(PREF_LABEL);
    keys.sort((a, b) => (order.indexOf(a) + 1 || 99) - (order.indexOf(b) + 1 || 99));
    const onToggle = async (key, value) => {
      // The API expects every preference in one request.
      const next = Object.fromEntries(keys.map((k) => [k, k === key ? value : Boolean(data[k])]));
      try {
        await update.mutateAsync(next);
        toast('Saved');
      } catch (err) {
        toast(`Email settings weren’t saved: ${err?.message || 'the server didn’t respond.'} Try again.`, 'error');
      }
    };
    body = keys.length ? (
      <div className="stack" role="group" aria-labelledby="st-email">
        {keys.map((k) => {
          const { label, hint } = prefLabel(k);
          return (
            <label key={k} className="check">
              <input type="checkbox" disabled={update.isPending} checked={Boolean(data[k])} onChange={(e) => onToggle(k, e.target.checked)} />
              <span className="stack-sm">
                <span className="strong">{label}</span>
                {hint && <span className="xsmall faint">{hint}</span>}
              </span>
            </label>
          );
        })}
      </div>
    ) : (
      <p className="small muted">No email settings are available for your account.</p>
    );
  }

  return (
    <section className="panel" aria-labelledby="st-email">
      <div className="panel-head"><h2 id="st-email">Email notifications</h2></div>
      <div className="panel-body stack">
        {q.data?.email && <p className="small muted">Sent to {q.data.email}. Changes save as you tick or untick.</p>}
        {body}
      </div>
    </section>
  );
}

function Appearance() {
  const { theme, setTheme } = useTheme();
  return (
    <section className="panel" aria-labelledby="st-look">
      <div className="panel-head"><h2 id="st-look">Appearance</h2></div>
      <div className="panel-body">
        <div className="row" role="radiogroup" aria-labelledby="st-look">
            {THEMES.map((t) => (
              <label key={t.value} className="chip-toggle">
                <input type="radio" name="theme" value={t.value} checked={(theme || 'auto') === t.value} onChange={() => setTheme(t.value)} />
                {t.label}
              </label>
            ))}
        </div>
      </div>
    </section>
  );
}

// Every screen is drawn anew in the new language, this one too: the list then gets its focus back.
let justPicked = false;

/** The language of menus, buttons and messages. Names of languages are in their own script, so anyone can find theirs. */
export function AppLanguagePanel() {
  const chosen = useSyncExternalStore(onAppLanguage, appLanguage);
  const box = useRef(null);
  const { hash } = useLocation();
  useEffect(() => {
    if (justPicked) box.current?.querySelector('select')?.focus();
    justPicked = false;
  }, []);
  useEffect(() => { if (hash === '#language') box.current?.scrollIntoView?.({ block: 'center' }); }, [hash]);
  return (
    <section className="panel" aria-labelledby="st-app-language" id="language" ref={box}>
      <div className="panel-head"><h2 id="st-app-language">{tx('Language of the app')}</h2></div>
      <div className="panel-body">
        <Field label={tx('Show menus, buttons and messages in')} hint={tx('Remembered on this device. Tenders, the bid file and Ask are translated. Company, Find, Billing and some notes from our checks are still in English.')}>
          {(p) => (
            <select className="select" value={chosen} onChange={(e) => { justPicked = true; setAppLanguage(e.target.value); }} {...p}>
              {APP_LANGUAGES.map((l) => <option key={l.code} value={l.code}>{l.native}</option>)}
            </select>
          )}
        </Field>
        {chosen !== 'en' && !isSpeaking() && (
          <Notice tone="warn" className="mt-3" action={<Button size="sm" onClick={() => window.location.reload()}>Reload</Button>}>
            This language could not be loaded. Check your connection and reload the page.
          </Notice>
        )}
      </div>
    </section>
  );
}

function ChannelAndLanguagePrefs() {
  const [phone, setPhone] = useState('');
  const [optIn, setOptIn] = useState(false);
  const [lang, setLang] = useState('en');
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(null);
  const [available, setAvailable] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const { toast } = useToast();

  useEffect(() => {
    let active = true;
    api.getChannelPrefs()
      .then((d) => {
        if (!active) return;
        setPhone(d?.whatsapp_phone || '');
        setOptIn(Boolean(d?.whatsapp_opt_in));
        setLang(d?.preferred_language || 'en');
        setAvailable(Boolean(d?.whatsapp_available));
        setLoadError(null);
      })
      .catch((err) => { if (active) setLoadError(err); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [attempt]);

  const onSave = async (e) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    try {
      const res = await api.updateChannelPrefs({
        whatsapp_phone: phone.trim() || null,
        whatsapp_opt_in: optIn,
        preferred_language: lang,
      });
      setPhone(res.whatsapp_phone || '');
      setOptIn(Boolean(res.whatsapp_opt_in));
      setLang(res.preferred_language || 'en');
      toast('Saved');
    } catch (err) {
      setError(err?.message || 'Could not save preferences.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="panel" aria-labelledby="st-whatsapp">
      <div className="panel-head"><h2 id="st-whatsapp">WhatsApp</h2></div>
      <form className="panel-body stack" onSubmit={onSave} noValidate>
        {loading ? (
          <SkeletonList rows={2} h={38} />
        ) : loadError ? (
          <ErrorState title="These settings didn’t load." error={loadError} onRetry={() => { setLoading(true); setAttempt((n) => n + 1); }} />
        ) : (
          <>
            {!available && (
              <Notice>WhatsApp messages are not switched on yet. You can save your number and choice now; until then reminders come by email and in the app.</Notice>
            )}
            <Field label="WhatsApp number" hint="With country code, for example +919876543210. Reply STOP at any time to stop.">
              {(p) => (
                <input
                  className="input"
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  placeholder="+919876543210"
                  maxLength={24}
                  {...p}
                />
              )}
            </Field>
            <label className="check">
              <input type="checkbox" checked={optIn} onChange={(e) => setOptIn(e.target.checked)} />
              <span className="stack-sm">
                <span className="strong">Send tender alerts on WhatsApp</span>
                <span className="xsmall faint">Deadline reminders, corrigenda, papers and guarantees about to expire, tender and bid file ready, low credits.</span>
              </span>
            </label>
            <Field label="Language of the messages">
              {(p) => (
                <select className="input" value={lang} onChange={(e) => setLang(e.target.value)} {...p}>
                  <option value="en">English</option>
                  <option value="hi">Hindi (हिन्दी)</option>
                  <option value="hinglish">Hinglish</option>
                </select>
              )}
            </Field>
            {error && <Notice tone="fail">{error}</Notice>}
            <div className="row">
              <Button type="submit" variant="primary" loading={saving}>Save preferences</Button>
            </div>
          </>
        )}
      </form>
    </section>
  );
}

export default function Settings() {
  useTitle('Settings');
  const { user, logout, refreshUser } = useAuth();
  const navigate = useNavigate();
  const qc = useQueryClient();

  const [everywhere, setEverywhere] = useState(false);

  const onSignOut = () => {
    logout();
    qc.clear();
    navigate('/login');
  };

  const onSignOutEverywhere = async () => {
    setEverywhere(true);
    try {
      await api.logoutEverywhere();
    } catch { /* still signed out locally */ }
    logout();
    qc.clear();
    navigate('/login');
  };

  return (
    <div className="page page-narrow">
      <div className="page-head">
        <div className="stack-sm grow">
          <p>Your account, emails and how BidBharo looks on this device.</p>
        </div>
      </div>
      <div className="stack">
        <AppLanguagePanel />
        <Profile key={user?.display_name || ''} user={user} refreshUser={refreshUser} />
        <Team company={user?.company_name} />
        <EmailPrefs />
        <ChannelAndLanguagePrefs />
        <Appearance />
        <section className="panel" aria-labelledby="st-signout">
          <div className="panel-head"><h2 id="st-signout">Sign out</h2></div>
          <div className="panel-body row-between">
            <p className="small muted grow">Signs you out on this device and clears your data from this browser.</p>
            <Button icon={LogOut} onClick={onSignOut}>Sign out</Button>
          </div>
          <div className="panel-body row-between">
            <p className="small muted grow">Lost a phone or used a shared computer? This signs you out on every device, including this one.</p>
            <Button variant="danger" loading={everywhere} onClick={onSignOutEverywhere}>Sign out of all devices</Button>
          </div>
        </section>
      </div>
    </div>
  );
}
