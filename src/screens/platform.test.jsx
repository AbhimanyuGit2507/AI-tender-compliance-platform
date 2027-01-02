import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../test/render';
import { AddCompanyDialog } from '../app/CompanySwitcher';
import { AdminCommsTab } from '../components/admin/AdminCommsTab';
import { api } from '../services/api';
import AcceptInvite from './AcceptInvite';
import Desk from './Desk';
import Find from './Find';
import Instruments from './Instruments';
import MarketIntel from './MarketIntel';
import { MoveCredits } from './billing/MoveCredits';
import { Team } from './settings/Team';
import { TeamStrip } from './tender/TeamStrip';
import { VerdictQuestion } from './tender/VerdictQuestion';

let user;
vi.mock('../context/AuthContext', () => ({ useAuth: () => ({ user, logout: vi.fn() }) }));

/** Answers at the HTTP boundary: routes = { 'METHOD /path': body | [status, detail] | (body) => body }. */
let calls;
function serve(routes) {
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    const key = `${init.method || 'GET'} ${String(url).split('?')[0]}`;
    const sent = init.body ? JSON.parse(init.body) : undefined;
    calls.push({ key, url: String(url), body: sent });
    const hit = typeof routes[key] === 'function' ? routes[key](sent) : routes[key];
    if (hit instanceof Response) return hit;
    const [status, json] = Array.isArray(hit) && typeof hit[0] === 'number' ? [hit[0], { detail: hit[1] }] : hit === undefined ? [404, { detail: { code: 'not_found', message: 'Not found' } }] : [200, hit];
    return new Response(JSON.stringify(json), { status, headers: { 'content-type': 'application/json' } });
  }));
}
const sent = (key) => calls.filter((c) => c.key === key);
const session = { access_token: 'tok', tenant_id: 'co2', token_type: 'bearer' };
let assign;

beforeEach(() => {
  calls = [];
  user = { user_id: 'u1', tenant_id: 'co1', email: 'a@b.in', workspace_role: 'owner' };
  assign = vi.fn();
  vi.stubGlobal('location', { ...window.location, assign, pathname: '/', search: '' });
  vi.spyOn(api, 'setAuth').mockImplementation(() => {});
});
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const companies = [
  { tenant_id: 'co1', name: 'Apna Infra', role: 'owner', credits: 500, is_current: true },
  { tenant_id: 'co2', name: 'Sai Works', role: 'owner', credits: 0, is_current: false },
];

describe('consultant desk', () => {
  const company = (over) => ({
    tenant_id: 'co1', name: 'Apna Infra', role: 'owner', credits: 500, open_tenders: 1, deadlines_count: 0, deadlines: [], verdicts: [],
    expiring_documents_count: 0, expiring_documents: [], emd_stuck: { total_inr: 0, count: 0, overdue_count: 0, items: [] }, ...over,
  });
  it('opens another client’s tender only after switching to that client', async () => {
    serve({
      'GET /api/workspaces/desk': {
        totals: { companies: 2, open_tenders: 2, deadlines_14d: 1, expiring_documents: 0, emd_stuck_inr: 250000 },
        companies: [company(), company({
          tenant_id: 'co2', name: 'Sai Works', deadlines_count: 1,
          deadlines: [{ tender_id: 't9', title: 'Bridge repair', closing_at: '2027-01-01T00:00:00Z', days_left: 2, bid_stage: 'preparing' }],
          emd_stuck: { total_inr: 250000, count: 1, overdue_count: 0, items: [{ id: 'i1', kind: 'emd', amount_inr: 250000, tender_title: 'Drain work' }] },
        })],
      },
      'POST /api/workspaces/co2/switch': session,
    });
    renderWithProviders(<Desk />);
    const sai = await screen.findByRole('region', { name: 'Sai Works' });
    expect(within(sai).getByText('in 2 days')).toBeInTheDocument();
    expect(within(sai).getByRole('button', { name: /EMD, Drain work/ })).toBeInTheDocument();
    await userEvent.click(within(sai).getByRole('button', { name: 'Bridge repair' }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith('/tenders/t9/overview'));
    expect(api.setAuth).toHaveBeenCalledWith('tok', 'co2');
  });

  it('retrying “Add a company” after a failed switch does not add it twice', async () => {
    let tries = 0;
    serve({
      'POST /api/workspaces': { ...companies[1], tenant_id: 'co3' },
      'POST /api/workspaces/co3/switch': () => (++tries === 1 ? [500, { code: 'server_error', message: 'Try again' }] : session),
    });
    renderWithProviders(<AddCompanyDialog onClose={() => {}} />);
    await userEvent.type(screen.getByLabelText('Company name'), 'New Client');
    await userEvent.click(screen.getByRole('button', { name: 'Add and open' }));
    await screen.findByText('Try again');
    await userEvent.click(screen.getByRole('button', { name: 'Add and open' }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith('/company/details'));
    expect(sent('POST /api/workspaces')).toHaveLength(1);
  });

  it('retries a failed credit transfer with the same key and uses a new one for another amount', async () => {
    serve({ 'GET /api/workspaces': companies, 'POST /api/workspaces/transfer': [409, { code: 'insufficient_balance', message: 'Only 50 can be moved.' }] });
    renderWithProviders(<MoveCredits />);
    await userEvent.click(await screen.findByRole('button', { name: 'Move credits' }));
    await userEvent.type(screen.getByLabelText('Credits'), '100');
    const go = () => userEvent.click(screen.getByRole('button', { name: 'Move 100 credits' }));
    await go();
    expect(await screen.findByText('Only 50 can be moved.')).toBeInTheDocument();
    await go();
    await userEvent.clear(screen.getByLabelText('Credits'));
    await userEvent.type(screen.getByLabelText('Credits'), '50');
    await userEvent.click(screen.getByRole('button', { name: 'Move 50 credits' }));
    await waitFor(() => expect(sent('POST /api/workspaces/transfer')).toHaveLength(3));
    const keys = sent('POST /api/workspaces/transfer').map((c) => c.body.idempotency_key);
    expect(keys[0]).toBe(keys[1]);
    expect(keys[2]).not.toBe(keys[0]);
    expect(sent('POST /api/workspaces/transfer')[0].body).toMatchObject({ from_tenant_id: 'co1', to_tenant_id: 'co2', credits: 100 });
  });
});

describe('invite', () => {
  const open = () => renderWithProviders(<Routes><Route path="/invite" element={<AcceptInvite />} /></Routes>, { route: '/invite?token=abc' });
  it('says who invited you and joins only when you accept', async () => {
    serve({
      'POST /api/team/invites/preview': { company_name: 'Sai Works', role: 'member', invited_by: 'Ravi', expires_at: '2027-01-01' },
      'POST /api/team/invites/accept': session,
    });
    open();
    expect(await screen.findByText(/Ravi invited you to work on tenders for Sai Works as member/)).toBeInTheDocument();
    expect(sent('POST /api/team/invites/accept')).toHaveLength(0);
    await userEvent.click(screen.getByRole('button', { name: 'Accept and open' }));
    await waitFor(() => expect(assign).toHaveBeenCalledWith('/today'));
    expect(sent('POST /api/team/invites/accept')[0].body).toEqual({ token: 'abc' });
  });
  it('confirms the email first when the server asks for it, then joins', async () => {
    let confirmed = false;
    serve({
      'POST /api/team/invites/preview': { company_name: 'Sai Works', role: 'member', invited_by: 'Ravi', expires_at: '2027-01-01' },
      'POST /api/team/invites/accept': () => (confirmed ? session : [403, { code: 'email_not_verified', message: 'Confirm your email first. Then join the company.' }]),
      'POST /api/auth/email/send-code': { email: 'a@b.in' },
      'POST /api/auth/email/confirm': () => { confirmed = true; return { credits_added: 0 }; },
    });
    open();
    await userEvent.click(await screen.findByRole('button', { name: 'Accept and open' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Send code' }));
    await userEvent.type(await screen.findByLabelText('Code'), '654321{Enter}');
    await waitFor(() => expect(assign).toHaveBeenCalledWith('/today'));
    expect(sent('POST /api/team/invites/accept')).toHaveLength(2);
  });
  it('explains an invite meant for another email', async () => {
    serve({ 'POST /api/team/invites/preview': [403, { code: 'invite_other_email', message: 'It was sent to another address.' }] });
    open();
    expect(await screen.findByText('This invite is for another email')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Sign in with that email' })).toBeInTheDocument();
  });
});

describe('team in settings', () => {
  const members = [
    { user_id: 'u1', name: 'Asha', email: 'a@b.in', role: 'owner', is_you: true },
    { user_id: 'u2', name: 'Ravi', email: 'r@b.in', role: 'member', is_you: false },
  ];
  it('shows the link when the invite email could not be sent', async () => {
    serve({
      'GET /api/team/members': { your_role: 'owner', can_manage: true, members, invites: [] },
      'POST /api/team/invites': { id: 'n1', email: 'x@y.in', role: 'viewer', email_sent: false, accept_url: 'https://app.test/invite?token=zz' },
    });
    renderWithProviders(<Team company="Apna Infra" />);
    await userEvent.type(await screen.findByLabelText('Invite by email'), 'x@y.in');
    await userEvent.selectOptions(screen.getByLabelText('Role'), 'viewer');
    await userEvent.click(screen.getByRole('button', { name: 'Invite' }));
    expect(await screen.findByText('https://app.test/invite?token=zz')).toBeInTheDocument();
    expect(sent('POST /api/team/invites')[0].body).toEqual({ email: 'x@y.in', role: 'viewer' });
  });
  it('lets a person whose email is not confirmed confirm it where they invite', async () => {
    let confirmed = false;
    serve({
      'GET /api/team/members': { your_role: 'admin', can_manage: true, members, invites: [] },
      'POST /api/team/invites': () => (confirmed ? { id: 'n1', email: 'x@y.in', role: 'member', email_sent: true, accept_url: 'https://app.test/i' }
        : [403, { code: 'email_not_verified', message: 'Confirm your email first. Then invite people.' }]),
      'POST /api/auth/email/send-code': { email: 'a@b.in' },
      'POST /api/auth/email/confirm': () => { confirmed = true; return { credits_added: 0 }; },
    });
    renderWithProviders(<Team company="Apna Infra" />);
    await userEvent.type(await screen.findByLabelText('Invite by email'), 'x@y.in');
    await userEvent.click(screen.getByRole('button', { name: 'Invite' }));
    await userEvent.click(await screen.findByRole('button', { name: 'Send code' }));
    await userEvent.type(await screen.findByLabelText('Code'), '654321{Enter}');
    await waitFor(() => expect(screen.queryByText(/Confirm your email first/)).toBeNull());
    expect(sent('POST /api/team/invites')).toHaveLength(1);
    await userEvent.click(screen.getByRole('button', { name: 'Invite' }));
    expect(await screen.findByText('Invite sent to x@y.in.')).toBeInTheDocument();
  });
  it('gives a member no management controls', async () => {
    serve({ 'GET /api/team/members': { your_role: 'member', can_manage: false, members: members.map((m) => ({ ...m, is_you: m.user_id === 'u2' })), invites: [] } });
    renderWithProviders(<Team company="Apna Infra" />);
    expect(await screen.findByText('Ravi')).toBeInTheDocument();
    expect(screen.queryByLabelText('Invite by email')).toBeNull();
    expect(screen.queryByRole('button', { name: /Remove/ })).toBeNull();
    expect(screen.getByRole('button', { name: 'Leave this company' })).toBeInTheDocument();
  });
  it('a viewer reads team notes but cannot change them', async () => {
    user.workspace_role = 'viewer';
    vi.spyOn(api, 'getTenderTeam').mockResolvedValue({
      review_status: 'draft', assigned_to_user_id: null, members: [{ id: 'u1', name: 'Asha' }],
      comments: [{ id: 'c1', author_name: 'Asha', body: 'Check the solvency clause', can_delete: false }],
    });
    renderWithProviders(<TeamStrip tenderId="t1" />);
    expect(await screen.findByText('Check the solvency clause')).toBeInTheDocument();
    expect(screen.getByLabelText('Sign-off:')).toBeDisabled();
    expect(screen.queryByLabelText('Note for your team')).toBeNull();
    expect(screen.queryByLabelText('Delete note')).toBeNull();
  });
});

describe('EMD recovery', () => {
  const item = {
    id: 'i1', kind: 'emd', mode: 'online', amount_inr: 250000, tender_id: 't1', tender_title: 'Drain work', status: 'refund_due',
    refund_due_on: null, refund_rule: null,
  };
  it('shows the total, says when no refund date is stated and downloads the next letter', async () => {
    const createObjectURL = vi.fn(() => 'blob:x');
    vi.stubGlobal('URL', Object.assign(window.URL, { createObjectURL, revokeObjectURL: vi.fn() }));
    serve({
      'GET /api/instruments': [item],
      'GET /api/instruments/summary': {
        locked_inr: 250000, refund_due_inr: 250000, expiring_30d: [], count_active: 0,
        stuck: { total_inr: 250000, count: 1, overdue_count: 0, items: [{ ...item, days_waiting: 40, due_on: null, overdue: false, next_letter: 'first_request' }] },
      },
      'POST /api/instruments/i1/letter': () => new Response('docx', { headers: { 'content-type': 'application/octet-stream', 'content-disposition': 'attachment; filename="refund.docx"' } }),
    });
    renderWithProviders(<Instruments />);
    expect(await screen.findByRole('heading', { name: /to get back/ })).toBeInTheDocument();
    expect(screen.getByText(/refund date not stated in the tender/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Refund request' }));
    await waitFor(() => expect(createObjectURL).toHaveBeenCalled());
    expect(sent('POST /api/instruments/i1/letter')[0].body).toEqual({ letter: 'first_request' });
  });
});

describe('was our verdict right', () => {
  const ask = { ask: true, can_answer: true, verdict: 'NOT_ELIGIBLE', feedback: null, clauses: [{ requirement_id: 'r1', category: 'turnover', title: 'Turnover 5 Cr', status: 'NON_COMPLIANT' }] };
  it('sends the reason and the clause that was wrong', async () => {
    serve({ 'GET /api/tenders/t1/verdict-feedback': ask, 'PUT /api/tenders/t1/verdict-feedback': { ...ask, ask: false } });
    renderWithProviders(<VerdictQuestion tenderId="t1" />);
    await userEvent.click(await screen.findByRole('button', { name: 'No' }));
    await userEvent.click(screen.getByRole('checkbox', { name: /Turnover 5 Cr/ }));
    await userEvent.type(screen.getByLabelText('What happened?'), 'They accepted us');
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(sent('PUT /api/tenders/t1/verdict-feedback')[0].body).toEqual({ was_right: false, reason: 'They accepted us', wrong_requirement_ids: ['r1'] }));
  });
});

describe('data that is not there', () => {
  it('award data: says it is not connected, with no numbers', async () => {
    serve({ 'GET /api/intel/awards': { available: false, code: 'not_connected', reason: 'x', data: null } });
    renderWithProviders(<MarketIntel />);
    expect(await screen.findByText('Award data isn’t connected yet')).toBeInTheDocument();
    expect(screen.queryByRole('table')).toBeNull();
  });
  it('award data: reads our field names and asks only when the state is submitted', async () => {
    serve({ 'GET /api/intel/awards': { available: true, data: { items: [{ name: 'ABC Ltd', contracts: 12, total_value_inr: 5e7, share_pct: 4.5, url: null }], total: { contracts: 12, value_inr: 5e7 }, note: null } } });
    renderWithProviders(<MarketIntel />);
    const row = (await screen.findByText('ABC Ltd')).closest('tr');
    expect(within(row).getByText('12')).toBeInTheDocument();
    expect(within(row).getByText('4.5%')).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText('State'), 'Goa');
    expect(sent('GET /api/intel/awards')).toHaveLength(1);
    await userEvent.click(screen.getByRole('button', { name: 'Show' }));
    await waitFor(() => expect(sent('GET /api/intel/awards')[1].url).toContain('state=Goa'));
  });
  it('find: a feed that is not connected is not “no matches”', async () => {
    serve({ 'GET /api/discovery/feed': [503, { code: 'feed_not_connected', message: 'x' }], 'GET /api/saved-searches': [] });
    renderWithProviders(<Find />);
    expect(await screen.findByText('Live tenders aren’t connected yet')).toBeInTheDocument();
    expect(screen.queryByText(/No open tenders match/)).toBeNull();
  });
  it('does not wait for a wake-up when the running app itself answered 503', async () => {
    const delays = api.wakeRetryDelays;
    api.wakeRetryDelays = [5];
    serve({ 'GET /api/x': [503, { code: 'feed_not_connected', message: 'x' }], 'GET /api/y': [503, 'Bad gateway'] });
    await act(async () => { await expect(api.request('/api/x')).rejects.toMatchObject({ code: 'feed_not_connected' }); });
    await act(async () => { await expect(api.request('/api/y')).rejects.toBeTruthy(); });
    api.wakeRetryDelays = delays;
    expect(sent('GET /api/x')).toHaveLength(1);
    expect(sent('GET /api/y')).toHaveLength(2);
  });
});

describe('admin broadcast', () => {
  it('keeps the key when sending again and changes it with the text', async () => {
    const sent = [];
    vi.spyOn(api, 'adminMessages').mockImplementation(async (path, method, body) => {
      if (path === 'messages') return { messages: [], control: {} };
      if (path === 'campaigns' && !method) return [];
      if (path.startsWith('audience')) return { count: 2, no_room_now: 0, in_hours: true, segments: { all_users: 'Everyone who said yes to tips' }, works: {} };
      sent.push(body);
      throw new Error('mail server down');
    });
    renderWithProviders(<AdminCommsTab />);
    await userEvent.click(screen.getByRole('tab', { name: 'Campaigns' }));
    await userEvent.type(await screen.findByLabelText('Subject'), 'News');
    const body = screen.getByLabelText('Message');
    await userEvent.type(body, 'Hello all');
    const go = async () => {
      await userEvent.click(await screen.findByRole('button', { name: 'Send' }));
      await userEvent.click(await screen.findByRole('button', { name: 'Send to 2' }));
      await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    };
    await go();
    await go();
    await userEvent.type(body, '!');
    await go();
    const keys = sent.map((p) => p.idempotency_key);
    expect(keys[0]).toMatch(/^[A-Za-z0-9-]{8,64}$/);
    expect(keys[1]).toBe(keys[0]);
    expect(keys[2]).not.toBe(keys[0]);
  });
});
