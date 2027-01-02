import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../../services/api';
import { describe as inWords, toFilters, toFind, toForm } from '../../lib/alerts';
import { calendarFile } from '../find/KeepTrack';
import { renderWithProviders } from '../../test/render';
import Alerts from '../Alerts';
import Find from '../Find';
import { MessageSettings, WhatsAppSettings } from '../settings/MessageSettings';

const PREFS = {
  email: 'me@example.in', email_problem: null, closing_days: [7, 3, 1, 0],
  streams: { tender_alerts: { email: true, whatsapp: true }, deadlines: { email: true, whatsapp: true }, updates: { email: true, whatsapp: true }, weekly_summary: { email: true }, tips: { email: false, whatsapp: false }, newsletter: { email: false } },
  whatsapp: { phone: '', on: false, verified: false, available: false, can_link: false },
};
const ROADS = { id: 'a1', name: 'Roads', filters: { words: 'road, culvert', state: 'maharashtra' }, email_digest: true, whatsapp: false, frequency: 'daily', new_count: 2, last_run_at: '2026-12-26T02:00:00Z', last_match_at: null };

let ideas;
beforeEach(() => {
  ideas = { ideas: [{ name: 'Solar in Goa', filters: { words: 'solar', state: 'goa' }, because: ['your completed works'] }], running: 1 };
  vi.spyOn(api, 'getAlertIdeas').mockImplementation(async () => ideas);
  vi.spyOn(api, 'listSavedSearches').mockResolvedValue([ROADS]);
  vi.spyOn(api, 'listWatches').mockResolvedValue([]);
  vi.spyOn(api, 'getMessagePrefs').mockResolvedValue(PREFS);
});
afterEach(() => vi.restoreAllMocks());

describe('alert filters', () => {
  it('keep their meaning from the form to the server and back', () => {
    const form = { ...toForm(null), words: 'road,  culvert ,', not_words: 'supply', state: 'goa', also: 'goa', min: '50 L', max: '2 Cr', emd_free: true };
    const { filters } = toFilters(form);
    expect(filters).toEqual({ words: 'road, culvert', not_words: 'supply', state: 'goa', value: '5000000-20000000', emd_free: '1' });
    expect(toFilters(toForm({ filters })).filters).toEqual(filters);
    expect(inWords(filters)).toEqual(['road, culvert', 'Goa', '₹50 L to ₹2 Cr', 'no EMD', 'without supply']);
  });

  it('keep every rupee when an alert is opened and saved again', () => {
    const filters = { value: '1234567-98765432', emd_max: '123456' };
    expect(toForm({ filters })).toMatchObject({ min: '₹12,34,567', max: '₹9,87,65,432', emd_max: '₹1,23,456' });
    expect(toFilters(toForm({ filters })).filters).toEqual(filters);
  });

  it('name the amount that cannot be read', () => {
    expect(toFilters({ ...toForm(null), max: 'two crore' }).error).toBe('max');
    expect(toFilters({ ...toForm(null), min: '2 Cr', max: '50 L' }).error).toBe('max');
  });

  it('open the same search on Find', () => {
    expect(toFind({ words: 'road, cement concrete', not_words: 'supply', state: 'goa' }).q).toBe('road -supply or "cement concrete" -supply');
    expect(toFind({ q: 'road' })).toMatchObject({ q: 'road', state: '' });
  });
});

describe('What a pack or pass runs', () => {
  const plan = (p) => ({ ideas: [], running: null, plan: { kind: 'pack', searches: 8, given: 10, until: '2099-12-28T02:00:00Z', whatsapp_a_week: 2, running: ['a1'], ...p } });

  it('says how many searches of the pack are left, and warns near the end', async () => {
    ideas = plan();
    api.listSavedSearches.mockResolvedValue([ROADS]);
    const { unmount } = renderWithProviders(<Alerts />, { route: '/alerts' });
    expect(await screen.findByText(/Your pack has 8 of 10 tender searches left, to use until 28 Dec 2099/)).toBeInTheDocument();
    expect(screen.queryByText('Not running')).toBeNull();
    unmount();
    ideas = { ideas: [], running: 1, plan: { kind: 'free', searches: 1, used: 10, until: null, whatsapp_a_week: 0, running: ['a1'] } };
    api.listSavedSearches.mockResolvedValue([ROADS, { ...ROADS, id: 'a2', name: 'Canals' }]);
    renderWithProviders(<Alerts />, { route: '/alerts' });
    expect(await screen.findByText(/The 10 tender searches of your pack are used\. Your first alert goes on free/)).toBeInTheDocument();
    expect(within(screen.getByText('Canals').closest('li')).getByText('Waiting for a credit pack')).toBeInTheDocument();
  });

  it('says the searches a day of the pass, and marks the alerts that do not fit', async () => {
    ideas = plan({ kind: 'pass', searches: 15, given: 0, whatsapp_a_week: null });
    api.listSavedSearches.mockResolvedValue([ROADS, { ...ROADS, id: 'a2', name: 'Canals' }]);
    renderWithProviders(<Alerts />, { route: '/alerts' });
    expect(await screen.findByText(/Your annual pass runs 15 searches a day until 28 Dec 2099/)).toBeInTheDocument();
    expect(screen.getByText(/delete one or use fewer states/)).toBeInTheDocument();
    expect(within(screen.getByText('Canals').closest('li')).getByText('Not running')).toBeInTheDocument();
    expect(within(screen.getByText('Roads').closest('li')).queryByText('Not running')).toBeNull();
  });

  it('says the limit on WhatsApp and that afternoons need the pass', async () => {
    ideas = plan();
    api.getMessagePrefs.mockResolvedValue({ ...PREFS, whatsapp: { ...PREFS.whatsapp, on: true, verified: true, available: true } });
    renderWithProviders(<Alerts />, { route: '/alerts?edit=a1' });
    const box = await screen.findByRole('dialog', { name: 'Change this alert' });
    expect(within(box).getByText(/Each run takes 1 of the 8 searches left/)).toBeInTheDocument();
    await userEvent.click(within(box).getByLabelText('Morning and afternoon'));
    await userEvent.click(within(box).getByLabelText('WhatsApp'));
    expect(within(box).getByText(/at most 2 messages a week while your pack has searches left/)).toBeInTheDocument();
    expect(within(box).getByText(/The afternoon run comes with the annual pass/)).toBeInTheDocument();
  });
});

describe('Tender alerts', () => {
  it('turns a suggestion into an alert', async () => {
    const create = vi.spyOn(api, 'createSavedSearch').mockResolvedValue({ id: 'n' });
    renderWithProviders(<Alerts />, { route: '/alerts' });
    await userEvent.click(await screen.findByRole('button', { name: 'Set this alert' }));
    const box = screen.getByRole('dialog', { name: 'New tender alert' });
    expect(within(box).getByLabelText('Your kind of work')).toHaveValue('solar');
    await userEvent.click(within(box).getByRole('button', { name: 'Set alert' }));
    await waitFor(() => expect(create).toHaveBeenCalledWith({ name: 'Solar in Goa', filters: { words: 'solar', state: 'goa' }, email_digest: true, whatsapp: false, frequency: 'daily' }));
  });

  it('opens the alert named in an email link, and shows what it would send', async () => {
    vi.spyOn(api, 'previewAlert').mockResolvedValue({ count: 60, too_many: true, items: [{ irn: 'T9', title: 'Road at Pen', value: '₹9 L', closing: '4 Jan', state: 'Maharashtra', verdict: 'NEEDS_PROFILE' }] });
    const change = vi.spyOn(api, 'updateSavedSearch').mockResolvedValue({});
    renderWithProviders(<Alerts />, { route: '/alerts?edit=a1' });
    const box = await screen.findByRole('dialog', { name: 'Change this alert' });
    await userEvent.click(within(box).getByRole('button', { name: 'Try it' }));
    expect(await within(box).findByText('50 or more tenders in the last 7 days')).toBeInTheDocument();
    expect(within(box).getByText(/too many to read/)).toBeInTheDocument();
    await userEvent.type(within(box).getByLabelText('Leave out tenders with these words'), 'supply');
    expect(within(box).queryByText(/too many to read/)).toBeNull();
    await userEvent.click(within(box).getByLabelText('Mondays'));
    await userEvent.click(within(box).getByRole('button', { name: 'Save changes' }));
    await waitFor(() => expect(change).toHaveBeenCalledWith('a1', expect.objectContaining({ frequency: 'weekly', filters: { ...ROADS.filters, not_words: 'supply' } })));
  });

  it('says so when the alert of a link is not here', async () => {
    renderWithProviders(<Alerts />, { route: '/alerts?edit=gone' });
    expect(await screen.findByText(/We couldn’t find this alert/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.queryByText(/We couldn’t find this alert/)).toBeNull();
  });

  it('says so when alerts do not run or mail does not arrive', async () => {
    ideas = { ideas: [], running: 0 };
    api.getMessagePrefs.mockResolvedValue({ ...PREFS, email_problem: 'bounced' });
    renderWithProviders(<Alerts />, { route: '/alerts' });
    expect(await screen.findByText('Waiting for a credit pack')).toBeInTheDocument();
    expect(await screen.findByText(/emails to me@example.in come back/)).toBeInTheDocument();
  });
});

describe('a link in an email', () => {
  it('goes through Find to a new alert', async () => {
    renderWithProviders(<Routes><Route path="/find" element={<Find />} /><Route path="/alerts" element={<Alerts />} /></Routes>, { route: '/find?alert=new' });
    expect(await screen.findByRole('dialog', { name: 'New tender alert' })).toBeInTheDocument();
  });
});

describe('message settings', () => {
  it('saves one tick at a time and hides WhatsApp while it is not available', async () => {
    const save = vi.spyOn(api, 'updateMessagePrefs').mockResolvedValue(PREFS);
    renderWithProviders(<MessageSettings />);
    await userEvent.click(await screen.findByRole('checkbox', { name: 'Tips and offers: Email' }));
    expect(save).toHaveBeenLastCalledWith({ streams: { tips: { email: true } } });
    await userEvent.click(screen.getByLabelText('3 days'));
    expect(save).toHaveBeenLastCalledWith({ closing_days: [7, 1, 0] });
    expect(screen.queryByRole('columnheader', { name: 'WhatsApp' })).toBeNull();
  });

  it('connects WhatsApp by a message from the person’s own phone', async () => {
    api.getMessagePrefs.mockResolvedValue({ ...PREFS, whatsapp: { ...PREFS.whatsapp, available: true, can_link: true } });
    vi.spyOn(api, 'getChannelPrefs').mockResolvedValue({ whatsapp_phone: '', whatsapp_opt_in: false, preferred_language: 'en' });
    vi.spyOn(api, 'getWhatsAppLink').mockResolvedValue({ url: 'https://wa.me/91?text=START%20ABC' });
    const tab = { location: {} };
    const open = vi.spyOn(window, 'open').mockReturnValue(tab);
    renderWithProviders(<WhatsAppSettings />);
    await userEvent.click(await screen.findByRole('button', { name: 'Connect WhatsApp' }));
    expect(open.mock.invocationCallOrder[0]).toBeLessThan(api.getWhatsAppLink.mock.invocationCallOrder[0]); // later the browser blocks it
    await waitFor(() => expect(tab.location.href).toBe('https://wa.me/91?text=START%20ABC'));
    expect(screen.getByRole('button', { name: 'I sent it' })).toBeInTheDocument();
    open.mockReturnValue(null);
    await userEvent.click(screen.getByRole('button', { name: 'Connect WhatsApp' }));
    expect(await screen.findByRole('link', { name: 'Open WhatsApp' })).toHaveAttribute('href', 'https://wa.me/91?text=START%20ABC');
  });
});

describe('calendar file', () => {
  it('ends at the closing time, or takes the whole day when no time is known', () => {
    const timed = calendarFile({ irn: 'T1', title: 'Road, Pen; phase 2', dates: { bid_submission_end: '2027-01-18T15:00:00+05:30' } }, 'https://x/explore/T1');
    expect(timed).toContain('DTEND:20270118T093000Z');
    expect(timed).toContain('SUMMARY:Bid closes: Road\\, Pen\\; phase 2');
    const day = calendarFile({ irn: 'T1', title: 'Road', dates: { bid_submission_end: '2027-01-18' } }, 'https://x/explore/T1');
    expect(day).toContain('DTSTART;VALUE=DATE:20270118\r\nDTEND;VALUE=DATE:20270119');
  });
});
