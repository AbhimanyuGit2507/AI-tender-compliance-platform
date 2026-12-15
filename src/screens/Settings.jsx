import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import { LogOut } from 'lucide-react';
import { Button, ErrorState, Field, Notice, SkeletonList, useToast } from '../ui';
import { useEmailPrefs, useUpdateEmailPrefs } from '../data/company';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import { useTitle } from '../lib/useTitle';
import api from '../services/api';

const PREF_LABEL = {
  tender_alerts_opt_in: {
    label: 'Tender alerts and deadline reminders',
    hint: 'New matching tenders and reminders before your tenders close.',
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
        <Profile key={user?.display_name || ''} user={user} refreshUser={refreshUser} />
        <EmailPrefs />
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
