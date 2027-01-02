import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { NavLink, Link, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  Home,
  Search,
  FolderKanban,
  Building2,
  Wallet,
  Settings as SettingsIcon,
  ShieldCheck,
  Plus,
  Coins,
  LogOut,
  Sun,
  Moon,
  Monitor,
  UploadCloud,
  FileText,
  X,
  Landmark,
  Languages,
  Award,
  BellRing,
} from 'lucide-react';
import { Button, CostNote, Dialog, Field, Menu, MenuItem, Notice, Working, cx, useToast } from '../ui';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import { useCredits, useTenders, useUploadTender } from '../data/hooks';
import { costState } from '../lib/costState';
import { TENDER_LANGUAGES, languageLabel } from '../lib/languages';
import { APP_LANGUAGES, appLanguage, msg, tx, txCredits } from '../lib/i18n';
import { useCan } from '../data/platform';
import { LANGUAGE_COSTS } from '../data/tender';
import { ShellCtx } from './shellContext';
import { NotificationsBell } from './Notifications';
import { AddCompanyDialog, CompanyMenuItems, CurrentCompany } from './CompanySwitcher';
import { SITE } from '../lib/site';

const PAGE_TITLES = {
  today: msg('Today'),
  find: msg('Find tenders'),
  tenders: msg('My tenders'),
  company: msg('Company'),
  instruments: msg('EMD and guarantees'),
  alerts: msg('Tender alerts'),
  intel: msg('Award data'),
  desk: msg('All companies'),
  invite: msg('Join a company'),
  billing: msg('Billing'),
  settings: msg('Settings'),
  admin: msg('Admin'),
};

/** Page name for the top bar: an h1 on top-level pages, a back link on a tender page. */
export function TopbarTitle() {
  const { pathname } = useLocation();
  const [first, second] = pathname.split('/').filter(Boolean);
  const title = PAGE_TITLES[first];
  if (!title) return null;
  if (first === 'tenders' && second) {
    return <Link to="/tenders" className="topbar-title topbar-title-link">{tx(title)}</Link>;
  }
  return <h1 className="topbar-title">{tx(title)}</h1>;
}
import { buildResumeUrl, stageToAction } from '../lib/resume';
import './shell.css';


export function Logo({ to = '/' }) {
  return (
    <Link to={to} className="logo" aria-label={tx('BidBharo home')}>
      <img className="logo-light" src="/bidbharo-logo-light.webp" alt="BidBharo" width="150" height="35" />
      <img className="logo-dark" src="/bidbharo-logo-dark.webp" alt="BidBharo" width="150" height="35" />
    </Link>
  );
}

const NAV = [
  { to: '/today', label: msg('Today'), icon: Home },
  { to: '/find', label: msg('Find tenders'), icon: Search },
  { to: '/alerts', label: msg('Tender alerts'), icon: BellRing },
  { to: '/intel', label: msg('Award data'), icon: Award, when: 'award_data' },
  { to: '/tenders', label: msg('My tenders'), icon: FolderKanban, count: true },
  { to: '/company', label: msg('Company'), icon: Building2 },
  { to: '/instruments', label: msg('EMD and guarantees'), icon: Landmark },
  { to: '/billing', label: msg('Billing'), icon: Wallet },
];

const MOBILE_NAV = [
  { to: '/today', label: msg('Today'), icon: Home },
  { to: '/find', label: msg('Find'), icon: Search },
  { to: '/tenders', label: msg('Tenders'), icon: FolderKanban },
  { to: '/company', label: msg('Company'), icon: Building2 },
];

function initials(user) {
  const src = user?.full_name || user?.name || user?.email || '?';
  return src
    .split(/[\s@.]+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((w) => w[0]?.toUpperCase())
    .join('');
}

export function AppShell() {
  const { user, logout } = useAuth();
  const { theme, setTheme } = useTheme();
  const navigate = useNavigate();
  const can = useCan();
  const credits = useCredits();
  const tenders = useTenders();
  const [addOpen, setAddOpen] = useState(false);
  const [creditsNeeded, setCreditsNeeded] = useState(null);
  const [suspended, setSuspended] = useState(false);
  const [companyOpen, setCompanyOpen] = useState(false);

  useEffect(() => {
    const onNeed = (e) => setCreditsNeeded(e.detail || {});
    const onSuspended = () => setSuspended(true);
    window.addEventListener('bidbharo:insufficient-credits', onNeed);
    window.addEventListener('bidbharo:suspended', onSuspended);
    return () => {
      window.removeEventListener('bidbharo:insufficient-credits', onNeed);
      window.removeEventListener('bidbharo:suspended', onSuspended);
    };
  }, []);

  const openAddTender = useCallback(() => setAddOpen(true), []);
  const closeAddTender = useCallback(() => setAddOpen(false), []);
  const ctx = useMemo(() => ({ openAddTender }), [openAddTender]);

  const activeCount = (tenders.data || []).filter((t) => !t.failed && ['new', 'reviewing', 'preparing'].includes(t.stage)).length;
  const isAdmin = ['admin', 'superadmin'].includes(user?.role);
  const balance = credits.data?.balance;

  const signOut = () => {
    logout();
    navigate('/login', { replace: true });
  };

  return (
    <ShellCtx.Provider value={ctx}>
      <a className="skip-link" href="#main">{tx('Skip to content')}</a>
      <div className="shell">
        <aside className="rail" aria-label={tx('Main')}>
          <div className="rail-logo"><Logo to="/today" /></div>
          <nav className="rail-nav">
            {NAV.filter((n) => !n.when || user?.[n.when]).map(({ to, label, icon: Icon, count }) => (
              <NavLink key={to} to={to} className="rail-link">
                <Icon aria-hidden="true" />
                {tx(label)}
                {count && activeCount > 0 && <span className="rail-count" aria-label={tx('{activeCount} active', { activeCount })}>{activeCount}</span>}
              </NavLink>
            ))}
          </nav>
          <div className="rail-foot">
            <NavLink to="/settings" className="rail-link"><SettingsIcon aria-hidden="true" />{tx('Settings')}</NavLink>
            {isAdmin && <NavLink to="/admin" className="rail-link"><ShieldCheck aria-hidden="true" />{tx('Admin')}</NavLink>}
          </div>
        </aside>

        <div className="main-col">
          <header className="topbar">
            <div className="topbar-logo"><Logo to="/today" /></div>
            <TopbarTitle />
            <CurrentCompany />
            <div className="grow" />
            {can.edit && <Button variant="primary" icon={Plus} onClick={openAddTender} aria-label={tx('Add tender')}><span className="hide-sm">{tx('Add tender')}</span></Button>}
            <NotificationsBell />
            <Link
              to="/billing"
              className={cx('credits-pill', typeof balance === 'number' && balance < (credits.data?.costs.read || 15) && 'low')}
              aria-label={typeof balance === 'number' ? tx('{count}. Open billing', { count: txCredits(balance) }) : tx('Credits. Open billing')}
            >
              <Coins aria-hidden="true" />
              {typeof balance === 'number' ? <span>{balance.toLocaleString('en-IN')}<span className="hide-sm"> {tx(balance === 1 ? 'credit' : 'credits')}</span></span> : '…'}
            </Link>
            <Menu
              label={tx('Account')}
              trigger={(p) => (
                <button type="button" className="avatar" aria-label={`${initials(user)}, ${tx('Account menu')}`} {...p}>{initials(user)}</button>
              )}
            >
              <div className="menu-label">{user?.email}</div>
              <MenuItem as={Link} to="/settings" icon={SettingsIcon}>{tx('Settings')}</MenuItem>
              <MenuItem as={Link} to="/billing" icon={Wallet}>{tx('Billing')}</MenuItem>
              <MenuItem as={Link} to="/alerts" icon={BellRing}>{tx('Tender alerts')}</MenuItem>
              <MenuItem as={Link} to="/instruments" icon={Landmark}>{tx('EMD and guarantees')}</MenuItem>
              <CompanyMenuItems onAdd={() => setCompanyOpen(true)} />
              <div className="menu-sep" />
              <div className="menu-label">{tx('Appearance')}</div>
              <MenuItem icon={Sun} aria-checked={theme === 'light'} onClick={() => setTheme('light')}>{tx('Light')}</MenuItem>
              <MenuItem icon={Moon} aria-checked={theme === 'dark'} onClick={() => setTheme('dark')}>{tx('Dark')}</MenuItem>
              <MenuItem icon={Monitor} aria-checked={theme === 'auto'} onClick={() => setTheme('auto')}>{tx('Match system')}</MenuItem>
              <div className="menu-sep" />
              <MenuItem as={Link} to="/settings#language" icon={Languages}><span lang="en">Language</span> · {APP_LANGUAGES.find((l) => l.code === appLanguage()).native}</MenuItem>
              <div className="menu-sep" />
              <MenuItem icon={LogOut} danger onClick={signOut}>{tx('Sign out')}</MenuItem>
            </Menu>
          </header>

          <main id="main" className="main" tabIndex={-1}>
            <Outlet />
          </main>
        </div>

        <nav className="bottom-tabs" aria-label={tx('Main')}>
          {MOBILE_NAV.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} className="bottom-tab">
              <Icon aria-hidden="true" />
              {tx(label)}
            </NavLink>
          ))}
        </nav>
      </div>

      <AddTenderDialog open={addOpen} onClose={closeAddTender} />
      {companyOpen && <AddCompanyDialog onClose={() => setCompanyOpen(false)} />}
      <NotEnoughCreditsDialog need={creditsNeeded} onClose={() => setCreditsNeeded(null)} />
      <Dialog
        open={suspended}
        title={tx('Your account is suspended')}
        footer={<Button variant="primary" onClick={signOut}>{tx('Sign out')}</Button>}
      >
        <p>{tx('You can’t use BidBharo until this is resolved. Write to {part} from your account email.', { part: <a href={`mailto:${SITE.supportEmail}?subject=Account%20suspended`}>{SITE.supportEmail}</a> })}</p>
      </Dialog>
    </ShellCtx.Provider>
  );
}

/* ── Add tender ───────────────────────────────────────── */
const ACCEPT = '.pdf,.docx,.xlsx,.xls';
const MAX_MB = 50;
const MAX_FILES = 10;

function titleFromFile(name) {
  return name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ').replace(/\s+/g, ' ').trim();
}

export function AddTenderDialog({ open, onClose }) {
  const navigate = useNavigate();
  const { toast } = useToast();
  const credits = useCredits();
  const upload = useUploadTender();
  const inputRef = useRef(null);
  const sending = useRef(null); // stops the upload
  const [files, setFiles] = useState([]);
  const [title, setTitle] = useState('');
  const [language, setLanguage] = useState('auto');
  const [error, setError] = useState('');
  const [dragging, setDragging] = useState(false);

  const resetUpload = upload.reset;
  // Stable so the dialog's focus trap never re-runs while typing (belt and braces with useOverlay's ref).
  const close = useCallback(() => {
    if (sending.current) {
      sending.current.abort();
      sending.current = null;
      toast(tx('Upload cancelled. If all of it had already reached us, you will find it in My tenders.'));
    }
    setFiles([]);
    setTitle('');
    setLanguage('auto');
    setError('');
    resetUpload();
    onClose();
  }, [onClose, resetUpload, toast]);

  const addFiles = (list) => {
    const incoming = [...list];
    const bad = incoming.find((f) => !/\.(pdf|docx|xlsx|xls)$/i.test(f.name));
    if (bad) return setError(tx('{name} can\'t be read. Use PDF, Word (.docx) or Excel (.xls, .xlsx).', { name: bad.name }));
    const big = incoming.find((f) => f.size > MAX_MB * 1024 * 1024);
    if (big) return setError(tx('{name} is larger than {MAX_MB} MB.', { name: big.name, MAX_MB }));
    const all = [...files, ...incoming];
    const next = all.slice(0, MAX_FILES);
    setError(all.length > MAX_FILES ? tx('{max} files fit in one upload, so {n} of them were left out. Add those on the tender page afterwards.', { max: MAX_FILES, n: all.length - MAX_FILES }) : '');
    setFiles(next);
    if (!title && next[0]) setTitle(titleFromFile(next[0].name));
  };

  const submit = async () => {
    if (!files.length) return setError(tx('Add the tender document (NIT) first.'));
    const ctrl = new AbortController();
    sending.current = ctrl;
    setError('');
    try {
      const res = await upload.mutateAsync({ files, title: title.trim() || titleFromFile(files[0].name), language, signal: ctrl.signal });
      if (ctrl.signal.aborted) return;
      sending.current = null;
      toast(tx('Tender added. Reading it now.'));
      close();
      navigate(`/tenders/${res.tender_id}/overview`);
    } catch (e) {
      if (ctrl.signal.aborted) return;
      sending.current = null;
      if (e.status === 402) close();
      else setError(e.message);
    }
  };

  const standard = costState('read', { costs: credits.data?.costs ?? { read: 15 }, dailyFree: credits.data?.dailyFreeAvailable });
  const extra = credits.data?.languageCosts?.language ?? LANGUAGE_COSTS.language;
  const chosen = TENDER_LANGUAGES.find((l) => l.code === language);
  const cost = chosen ? { credits: (standard.credits || 0) + extra, note: tx('Refunded if it fails'), reason: 'charge' } : standard;

  return (
    <Dialog
      open={open}
      onClose={close}
      busy={upload.isPending}
      title={tx('Add a tender')}
      description={tx('Upload the tender document (NIT). Add the BOQ and any corrigenda too if you have them.')}
      footer={
        <>
          <CostNote cost={cost} className="dialog-foot-note" />
          <Button variant="ghost" onClick={close}>{tx('Cancel')}</Button>
          <Button variant="primary" onClick={submit} loading={upload.isPending} busyLabel={tx('Uploading…')} cost={cost} costNote={false} disabled={!files.length}>
            {tx('Read tender')}
          </Button>
        </>
      }
    >
      <div className="stack">
        <button
          type="button"
          className={cx('dropzone', dragging && 'dragging')}
          onClick={() => inputRef.current?.click()}
          onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => { e.preventDefault(); setDragging(false); addFiles(e.dataTransfer.files); }}
        >
          <UploadCloud aria-hidden="true" />
          <span className="strong">{tx('Choose files or drop them here')}</span>
          <span className="faint small">{tx('PDF, Word or Excel · up to {MAX_MB} MB each', { MAX_MB })}</span>
        </button>
        <input ref={inputRef} type="file" accept={ACCEPT} multiple hidden onChange={(e) => { addFiles(e.target.files); e.target.value = ''; }} />

        {files.length > 0 && (
          <ul className="file-list" aria-label={tx('Files to upload')}>
            {files.map((f, i) => (
              <li key={`${f.name}-${i}`}>
                <FileText aria-hidden="true" />
                <span className="grow">{f.name}</span>
                <span className="faint xsmall num">{tx('{size} MB', { size: (f.size / 1024 / 1024).toFixed(1) })}</span>
                <button type="button" className="icon-btn" aria-label={tx('Remove {name}', { name: f.name })} onClick={() => setFiles(files.filter((_, j) => j !== i))}>
                  <X aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        )}

        {files.length > 0 && (
          <Field label={tx('Tender name')} hint={tx('Shown in your list. You can change it later.')}>
            {(p) => <input className="input" value={title} onChange={(e) => setTitle(e.target.value)} {...p} />}
          </Field>
        )}

        <Field label={tx('Language of the notice')} hint={chosen ? undefined : tx('Usually found by itself. We ask you before a notice in an Indian language costs more.')}>
          {(p) => (
            <select className="select" value={language} onChange={(e) => setLanguage(e.target.value)} {...p}>
              <option value="auto">{tx('Find it for me')}</option>
              {TENDER_LANGUAGES.map((l) => <option key={l.code} value={l.code}>{languageLabel(l)}</option>)}
            </select>
          )}
        </Field>

        {upload.isPending && <Working kind="upload" label={files.length > 1 ? tx('Uploading {files} files', { files: files.length }) : tx('Uploading {name}', { name: files[0]?.name || '' })} />}
        {error && <Notice tone="fail">{error}</Notice>}

        <p className="small muted">
          {chosen
            ? `${standard.credits === 0 ? `${tx('Your free read for today covers the reading.')} ` : ''}${tx('Support for {name} adds {extra} credits now, and 20% to eligibility and the bid file. If the notice turns out to be in English, the extra comes back.', { name: tx(chosen.name), extra })}`
            : cost.credits === 0
            ? tx('Your free read for today covers this tender.')
            : tx('Reading a tender uses {credits} credits.', { credits: cost.credits })}{' '}
          {tx('If we can\'t read the document, the credits come back automatically.')}
        </p>
        <p className="small muted">
          {tx('No PDF yet? {part} instead.', { part: <Link to="/find" onClick={close}>{tx('Pick an open tender')}</Link> })}
        </p>
      </div>
    </Dialog>
  );
}

/* ── 402 ──────────────────────────────────────────────── */
export function NotEnoughCreditsDialog({ need, onClose }) {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  if (!need) return null;
  // On a tender page, Billing offers the way back to the blocked action after payment.
  const action = stageToAction(need.stage);
  const billingUrl = action && pathname.startsWith('/tenders/') ? buildResumeUrl(pathname, action) : '/billing';
  const required = need.required;
  const available = need.available;
  return (
    <Dialog
      open
      onClose={onClose}
      title={need.code === 'import_trial_used' ? tx('Free imports used up') : tx('Not enough credits')}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>{tx('Not now')}</Button>
          <Button variant="primary" onClick={() => { onClose(); navigate(billingUrl); }}>{tx('Buy credits')}</Button>
        </>
      }
    >
      <p>
        {typeof required === 'number' && typeof available === 'number'
          ? tx('This needs {count}. You have {count2}.', { count: txCredits(required), count2: txCredits(available) })
          : need.message || tx('You don’t have enough credits for this.')}
      </p>
    </Dialog>
  );
}
