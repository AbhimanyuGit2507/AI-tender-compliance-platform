import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { LogOut } from 'lucide-react';
import { Button, Field, Notice, useToast } from '../ui';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import { useTitle } from '../lib/useTitle';
import { APP_LANGUAGES, appLanguage, isSpeaking, msg, onAppLanguage, setAppLanguage, tx } from '../lib/i18n';
import api from '../services/api';
import { AccountData } from './settings/AccountData';
import { Team } from './settings/Team';
import { MessageSettings, WhatsAppSettings } from './settings/MessageSettings';
import './platform.css';

const THEMES = [
  { value: 'light', label: msg('Light') },
  { value: 'dark', label: msg('Dark') },
  { value: 'auto', label: msg('Match system') },
];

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
      toast(tx('Saved'));
    } catch (err) {
      setError(err?.message || tx('The server didn’t respond.'));
    } finally {
      setSaving(false);
    }
  };

  return (
    <section className="panel" aria-labelledby="st-profile">
      <div className="panel-head"><h2 id="st-profile">{tx('Profile')}</h2></div>
      <form className="panel-body stack" onSubmit={onSubmit} noValidate>
        <Field label={tx('Your name')} hint={tx('Shown on your account. Bid forms use the signatory name from Company.')}>
          {(p) => <input className="input" value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" maxLength={255} {...p} />}
        </Field>
        <Field label={tx('Email')} hint={tx('You sign in with this email. It can’t be changed here.')}>
          {(p) => <input className="input" value={user?.email || ''} readOnly {...p} />}
        </Field>
        {error && <Notice tone="fail">{tx('Your name wasn’t saved: {reason} Try again.', { reason: error })}</Notice>}
        <div className="row">
          <Button type="submit" variant="primary" disabled={!dirty} loading={saving}>{tx('Save name')}</Button>
        </div>
      </form>
    </section>
  );
}

function Appearance() {
  const { theme, setTheme } = useTheme();
  return (
    <section className="panel" aria-labelledby="st-look">
      <div className="panel-head"><h2 id="st-look">{tx('Appearance')}</h2></div>
      <div className="panel-body">
        <div className="row" role="radiogroup" aria-labelledby="st-look">
            {THEMES.map((t) => (
              <label key={t.value} className="chip-toggle">
                <input type="radio" name="theme" value={t.value} checked={(theme || 'auto') === t.value} onChange={() => setTheme(t.value)} />
                {tx(t.label)}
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
        <Field label={tx('Show menus, buttons and messages in')} hint={tx('Remembered on this device. Tenders, the bid file, Ask, Company, Find, EMD and Billing are translated. Some messages from the server and the notes from our checks are still in English.')}>
          {(p) => (
            <select className="select" value={chosen} onChange={(e) => { justPicked = true; setAppLanguage(e.target.value); }} {...p}>
              {APP_LANGUAGES.map((l) => <option key={l.code} value={l.code}>{l.native}</option>)}
            </select>
          )}
        </Field>
        {/* Without the texts there is nothing to translate this with. */}
        {chosen !== 'en' && !isSpeaking() && (
          <Notice tone="warn" className="mt-3" action={<Button size="sm" onClick={() => window.location.reload()}>Reload</Button>}>
            This language could not be loaded. Check your connection and reload the page.
          </Notice>
        )}
      </div>
    </section>
  );
}

export default function Settings() {
  useTitle(tx('Settings'));
  const { user, logout, refreshUser } = useAuth();
  const navigate = useNavigate();

  const [everywhere, setEverywhere] = useState(false);

  const onSignOut = () => {
    logout();
    navigate('/login');
  };

  const onSignOutEverywhere = async () => {
    setEverywhere(true);
    try {
      await api.logoutEverywhere();
    } catch { /* still signed out locally */ }
    logout();
    navigate('/login');
  };

  return (
    <div className="page page-narrow">
      <div className="page-head">
        <div className="stack-sm grow">
          <p>{tx('Your account, emails and how BidBharo looks on this device.')}</p>
        </div>
      </div>
      <div className="stack">
        <AppLanguagePanel />
        <Profile key={user?.display_name || ''} user={user} refreshUser={refreshUser} />
        <Team company={user?.company_name} />
        <MessageSettings />
        <WhatsAppSettings />
        <Appearance />
        <section className="panel" aria-labelledby="st-signout">
          <div className="panel-head"><h2 id="st-signout">{tx('Sign out')}</h2></div>
          <div className="panel-body row-between">
            <p className="small muted grow">{tx('Signs you out on this device and clears your data from this browser.')}</p>
            <Button icon={LogOut} onClick={onSignOut}>{tx('Sign out')}</Button>
          </div>
          <div className="panel-body row-between">
            <p className="small muted grow">{tx('Lost a phone or used a shared computer? This signs you out on every device, including this one.')}</p>
            <Button variant="danger" loading={everywhere} onClick={onSignOutEverywhere}>{tx('Sign out of all devices')}</Button>
          </div>
        </section>
        <AccountData />
      </div>
    </div>
  );
}
