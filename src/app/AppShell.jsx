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
  Award,
} from 'lucide-react';
import { Button, CostNote, Dialog, Field, Menu, MenuItem, Notice, Working, cx, useToast } from '../ui';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import { useCredits, useTenders, useUploadTender } from '../data/hooks';
import { formatCredits } from '../lib/format';
import { costState } from '../lib/costState';
import { TENDER_LANGUAGES } from '../lib/languages';
import { LANGUAGE_COSTS } from '../data/tender';
import { ShellCtx } from './shellContext';
import { NotificationsBell } from './Notifications';
import { AddCompanyDialog, CompanyMenuItems, CurrentCompany } from './CompanySwitcher';
import { SITE } from '../lib/site';

const PAGE_TITLES = {
  today: 'Today',
  find: 'Find tenders',
  tenders: 'My tenders',
  company: 'Company',
  instruments: 'EMD and guarantees',
  intel: 'Award data',
  desk: 'All companies',
  invite: 'Join a company',
  billing: 'Billing',
  settings: 'Settings',
  admin: 'Admin',
};

/** Page name for the top bar: an h1 on top-level pages, a back link on a tender page. */
export function TopbarTitle() {
  const { pathname } = useLocation();
  const [first, second] = pathname.split('/').filter(Boolean);
  const title = PAGE_TITLES[first];
  if (!title) return null;
  if (first === 'tenders' && second) {
    return <Link to="/tenders" className="topbar-title topbar-title-link">{title}</Link>;
  }
  return <h1 className="topbar-title">{title}</h1>;
}
import { buildResumeUrl, stageToAction } from '../lib/resume';
import './shell.css';


export function Logo({ to = '/' }) {
  return (
    <Link to={to} className="logo" aria-label="BidBharo home">
      <img className="logo-light" src="/bidbharo-logo-light.webp" alt="BidBharo" width="150" height="35" />
      <img className="logo-dark" src="/bidbharo-logo-dark.webp" alt="BidBharo" width="150" height="35" />
    </Link>
  );
}

const NAV = [
  { to: '/today', label: 'Today', icon: Home },
  { to: '/find', label: 'Find tenders', icon: Search },
  { to: '/intel', label: 'Award data', icon: Award },
  { to: '/tenders', label: 'My tenders', icon: FolderKanban, count: true },
  { to: '/company', label: 'Company', icon: Building2 },
  { to: '/instruments', label: 'EMD and guarantees', icon: Landmark },
  { to: '/billing', label: 'Billing', icon: Wallet },
];

const MOBILE_NAV = [
  { to: '/today', label: 'Today', icon: Home },
  { to: '/find', label: 'Find', icon: Search },
  { to: '/tenders', label: 'Tenders', icon: FolderKanban },
  { to: '/company', label: 'Company', icon: Building2 },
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
      <a className="skip-link" href="#main">Skip to content</a>
      <div className="shell">
        <aside className="rail" aria-label="Main">
          <div className="rail-logo"><Logo to="/today" /></div>
          <nav className="rail-nav">
            {NAV.map(({ to, label, icon: Icon, count }) => (
              <NavLink key={to} to={to} className="rail-link">
                <Icon aria-hidden="true" />
                {label}
                {count && activeCount > 0 && <span className="rail-count" aria-label={`${activeCount} active`}>{activeCount}</span>}
              </NavLink>
            ))}
          </nav>
          <div className="rail-foot">
            <NavLink to="/settings" className="rail-link"><SettingsIcon aria-hidden="true" />Settings</NavLink>
            {isAdmin && <NavLink to="/admin" className="rail-link"><ShieldCheck aria-hidden="true" />Admin</NavLink>}
          </div>
        </aside>

        <div className="main-col">
          <header className="topbar">
            <div className="topbar-logo"><Logo to="/today" /></div>
            <TopbarTitle />
            <CurrentCompany />
            <div className="grow" />
            <Button variant="primary" icon={Plus} onClick={openAddTender} aria-label="Add tender"><span className="hide-sm">Add tender</span></Button>
            <NotificationsBell />
            <Link
              to="/billing"
              className={cx('credits-pill', typeof balance === 'number' && balance < (credits.data?.costs.read || 15) && 'low')}
              aria-label={typeof balance === 'number' ? `${formatCredits(balance)}. Open billing` : 'Credits. Open billing'}
            >
              <Coins aria-hidden="true" />
              {typeof balance === 'number' ? <span>{balance.toLocaleString('en-IN')}<span className="hide-sm"> {balance === 1 ? 'credit' : 'credits'}</span></span> : '…'}
            </Link>
            <Menu
              label="Account"
              trigger={(p) => (
                <button type="button" className="avatar" aria-label="Account menu" {...p}>{initials(user)}</button>
              )}
            >
              <div className="menu-label">{user?.email}</div>
              <MenuItem as={Link} to="/settings" icon={SettingsIcon}>Settings</MenuItem>
              <MenuItem as={Link} to="/billing" icon={Wallet}>Billing</MenuItem>
              <MenuItem as={Link} to="/instruments" icon={Landmark}>EMD and guarantees</MenuItem>
              <CompanyMenuItems onAdd={() => setCompanyOpen(true)} />
              <div className="menu-sep" />
              <div className="menu-label">Appearance</div>
              <MenuItem icon={Sun} aria-checked={theme === 'light'} onClick={() => setTheme('light')}>Light</MenuItem>
              <MenuItem icon={Moon} aria-checked={theme === 'dark'} onClick={() => setTheme('dark')}>Dark</MenuItem>
              <MenuItem icon={Monitor} aria-checked={theme === 'auto'} onClick={() => setTheme('auto')}>Match system</MenuItem>
              <div className="menu-sep" />
              <MenuItem icon={LogOut} danger onClick={signOut}>Sign out</MenuItem>
            </Menu>
          </header>

          <main id="main" className="main" tabIndex={-1}>
            <Outlet />
          </main>
        </div>

        <nav className="bottom-tabs" aria-label="Main">
          {MOBILE_NAV.map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} className="bottom-tab">
              <Icon aria-hidden="true" />
              {label}
            </NavLink>
          ))}
        </nav>
      </div>

      <AddTenderDialog open={addOpen} onClose={closeAddTender} />
      {companyOpen && <AddCompanyDialog onClose={() => setCompanyOpen(false)} />}
      <NotEnoughCreditsDialog need={creditsNeeded} onClose={() => setCreditsNeeded(null)} />
      <Dialog
        open={suspended}
        title="Your account is suspended"
        footer={<Button variant="primary" onClick={signOut}>Sign out</Button>}
      >
        <p>You can’t use BidBharo until this is resolved. Write to <a href={`mailto:${SITE.supportEmail}?subject=Account%20suspended`}>{SITE.supportEmail}</a> from your account email.</p>
      </Dialog>
    </ShellCtx.Provider>
  );
}

/* ── Add tender ───────────────────────────────────────── */
const ACCEPT = '.pdf,.docx,.xlsx,.xls';
const MAX_MB = 50;

function titleFromFile(name) {
  return name.replace(/\.[^.]+$/, '').replace(/[_-]+/g, ' ').replace(/\s+/g, ' ').trim();
}

export function AddTenderDialog({ open, onClose }) {
  const navigate = useNavigate();
  const { toast } = useToast();
  const credits = useCredits();
  const upload = useUploadTender();
  const inputRef = useRef(null);
  const [files, setFiles] = useState([]);
  const [title, setTitle] = useState('');
  const [language, setLanguage] = useState('auto');
  const [error, setError] = useState('');
  const [dragging, setDragging] = useState(false);

  const resetUpload = upload.reset;
  // Stable so the dialog's focus trap never re-runs while typing (belt and braces with useOverlay's ref).
  const close = useCallback(() => {
    setFiles([]);
    setTitle('');
    setLanguage('auto');
    setError('');
    resetUpload();
    onClose();
  }, [onClose, resetUpload]);

  const addFiles = (list) => {
    const incoming = [...list];
    const bad = incoming.find((f) => !/\.(pdf|docx|xlsx|xls)$/i.test(f.name));
    if (bad) return setError(`${bad.name} can't be read. Use PDF, Word (.docx) or Excel (.xls, .xlsx).`);
    const big = incoming.find((f) => f.size > MAX_MB * 1024 * 1024);
    if (big) return setError(`${big.name} is larger than ${MAX_MB} MB.`);
    setError('');
    const next = [...files, ...incoming].slice(0, 10);
    setFiles(next);
    if (!title && next[0]) setTitle(titleFromFile(next[0].name));
  };

  const submit = async () => {
    if (!files.length) return setError('Add the tender document (NIT) first.');
    try {
      const res = await upload.mutateAsync({ files, title: title.trim() || titleFromFile(files[0].name), language });
      toast('Tender added. Reading it now.');
      close();
      navigate(`/tenders/${res.tender_id}/overview`);
    } catch (e) {
      if (e.status === 402) close();
      else setError(e.message);
    }
  };

  const standard = costState('read', { costs: credits.data?.costs ?? { read: 15 }, dailyFree: credits.data?.dailyFreeAvailable });
  const extra = credits.data?.languageCosts?.language ?? LANGUAGE_COSTS.language;
  const chosen = TENDER_LANGUAGES.find((l) => l.code === language);
  const cost = chosen ? { credits: (standard.credits || 0) + extra, note: 'Refunded if it fails', reason: 'charge' } : standard;

  return (
    <Dialog
      open={open}
      onClose={close}
      title="Add a tender"
      description="Upload the tender document (NIT). Add the BOQ and any corrigenda too if you have them."
      footer={
        <>
          <CostNote cost={cost} className="dialog-foot-note" />
          <Button variant="ghost" onClick={close}>Cancel</Button>
          <Button variant="primary" onClick={submit} loading={upload.isPending} busyLabel="Uploading…" cost={cost} costNote={false} disabled={!files.length}>
            Read tender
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
          <span className="strong">Choose files or drop them here</span>
          <span className="faint small">PDF, Word or Excel · up to {MAX_MB} MB each</span>
        </button>
        <input ref={inputRef} type="file" accept={ACCEPT} multiple hidden onChange={(e) => { addFiles(e.target.files); e.target.value = ''; }} />

        {files.length > 0 && (
          <ul className="file-list" aria-label="Files to upload">
            {files.map((f, i) => (
              <li key={`${f.name}-${i}`}>
                <FileText aria-hidden="true" />
                <span className="grow">{f.name}</span>
                <span className="faint xsmall num">{(f.size / 1024 / 1024).toFixed(1)} MB</span>
                <button type="button" className="icon-btn" aria-label={`Remove ${f.name}`} onClick={() => setFiles(files.filter((_, j) => j !== i))}>
                  <X aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        )}

        {files.length > 0 && (
          <Field label="Tender name" hint="Shown in your list. You can change it later.">
            {(p) => <input className="input" value={title} onChange={(e) => setTitle(e.target.value)} {...p} />}
          </Field>
        )}

        <Field label="Language of the notice" hint={chosen ? undefined : 'Usually found by itself. We ask you before a notice in an Indian language costs more.'}>
          {(p) => (
            <select className="select" value={language} onChange={(e) => setLanguage(e.target.value)} {...p}>
              <option value="auto">Find it for me</option>
              {TENDER_LANGUAGES.map((l) => <option key={l.code} value={l.code}>{l.name} ({l.native})</option>)}
            </select>
          )}
        </Field>

        {upload.isPending && <Working kind="upload" label={files.length > 1 ? `Uploading ${files.length} files` : `Uploading ${files[0]?.name || 'the file'}`} />}
        {error && <Notice tone="fail">{error}</Notice>}

        <p className="small muted">
          {chosen
            ? `${standard.credits === 0 ? 'Your free read for today covers the reading. ' : ''}Support for ${chosen.name} adds ${extra} credits now, and 20% to eligibility and the bid file. If the notice turns out to be in English, the extra comes back.`
            : cost.credits === 0
            ? 'Your free read for today covers this tender.'
            : `Reading a tender uses ${cost.credits} credits.`}{' '}
          If we can't read the document, the credits come back automatically.
        </p>
        <p className="small muted">
          No PDF yet? <Link to="/find" onClick={close}>Pick an open tender</Link> instead.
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
      title={need.code === 'import_trial_used' ? 'Free imports used up' : 'Not enough credits'}
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>Not now</Button>
          <Button variant="primary" onClick={() => { onClose(); navigate(billingUrl); }}>Buy credits</Button>
        </>
      }
    >
      <p>
        {typeof required === 'number' && typeof available === 'number'
          ? `This needs ${formatCredits(required)}. You have ${formatCredits(available)}.`
          : need.message || 'You don’t have enough credits for this.'}
      </p>
    </Dialog>
  );
}
