import { screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../test/render';
import { toTender } from '../data/tender';
import Alerts from './Alerts';
import Details from './company/Details';
import Documents from './company/Documents';
import { EligibilityTab } from './tender/EligibilityTab';
import { AddFilesButton } from './tender/AddFilesButton';
import { NextActionButton, StageSelect } from './shared/TenderBits';
import Today from './Today';

let user;
let vault;
vi.mock('../context/AuthContext', () => ({ useAuth: () => ({ user, logout: vi.fn() }) }));

const ONLY = 'Only the owner, admins and members can change this.';
const t = toTender({ id: 't1', title: 'Road work', status: 'ready', unlocked_stages: ['read'], bid_stage: 'reviewing', summary: {}, requirements_count: 1 });

beforeEach(() => {
  user = { user_id: 'u1', tenant_id: 'co1', workspace_role: 'viewer' };
  vault = { body: { company_name: 'A', certificates: [{ id: 'c1', name: 'ISO 9001' }] } };
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    const path = String(url).split('?')[0];
    const body = path.endsWith('/company/vault') ? vault.body : path.endsWith('/credits') ? { available_credits: 100, costs: { eligibility: 25 } }
      : path.endsWith('/alerts/searches') ? [{ id: 'a1', name: 'Roads', filters: {}, frequency: 'daily' }]
        : path.endsWith('/company/documents') ? [{ id: 'd1', filename: 'gst.pdf', doc_type: 'custom', analysis_status: 'done' }]
          : path.endsWith('/messages/preferences') ? { streams: { tender_alerts: { email: true } }, whatsapp: {} }
          : /tenders$|watches|ideas|pending/.test(path) ? [] : {};
    return new Response(JSON.stringify(body), { status: vault.status && path.endsWith('/company/vault') ? vault.status : 200, headers: { 'content-type': 'application/json' } });
  }));
});
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('a viewer', () => {
  it('sees the stage but no way to change or spend', async () => {
    renderWithProviders(<><StageSelect tender={t} /><NextActionButton tender={t} /><AddFilesButton tenderId="t1" label="Upload BOQ" /></>);
    expect(screen.getByText('Reviewing')).toBeInTheDocument();
    expect(screen.queryByRole('combobox')).toBeNull();
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('reads what a check gives, without the pay button', async () => {
    renderWithProviders(<EligibilityTab t={t} />);
    expect(await screen.findByText(ONLY)).toBeInTheDocument();
    expect(screen.getByText('Find out if you can bid')).toBeInTheDocument();
    expect(screen.queryByRole('button')).toBeNull();
  });

  it('reads the company form, locked', () => {
    renderWithProviders(<Details vault={vault.body} />);
    expect(screen.getByText(ONLY)).toBeInTheDocument();
    expect(screen.getByLabelText('Company name')).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Save details' })).toBeDisabled();
  });

  it('reads the alerts', async () => {
    renderWithProviders(<Alerts />, { route: '/alerts?edit=a1' });
    expect(await screen.findByText('Roads')).toBeInTheDocument();
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(screen.queryByRole('button')).toBeNull();
  });
});

describe('a member', () => {
  it('may add papers but not delete them', async () => {
    user = { ...user, workspace_role: 'member' };
    renderWithProviders(<Documents vault={vault.body} />);
    expect(await screen.findByRole('button', { name: 'Replace' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Delete' })).toBeNull();
    expect(screen.queryByRole('button', { name: /Remove ISO/ })).toBeNull();
    expect(screen.queryByText(ONLY)).toBeNull();
  });
});

describe('Today', () => {
  it('does not ask for company details it could not load', async () => {
    user = { ...user, workspace_role: 'owner' };
    vault = { body: { detail: 'down' }, status: 500 };
    renderWithProviders(<Today />);
    expect(await screen.findByText('Add your first tender')).toBeInTheDocument();
    expect(screen.queryByText('Tell us your company name')).toBeNull();
    expect(screen.queryByText('Add your company papers')).toBeNull();
  });
});
