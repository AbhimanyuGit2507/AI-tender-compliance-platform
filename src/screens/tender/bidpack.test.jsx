import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { renderWithProviders } from '../../test/render';
import api from '../../services/api';
import { BidFileTab } from './BidFileTab';
import { BoqTab } from './BoqTab';
import { speak } from '../../lib/i18n';
import hi from '../../lib/messages/hi.json';

const t = { id: 't1', title: 'Road', refNo: 'R/1', unlocked: ['eligibility', 'bid_file'] };
const item = (x) => ({ kind: 'form', cover: 1, state: 'ready', note: '', who: null, needs: [], source: null, fields: [], attachments: [], files: [], signed_off: false, ai: false, has_document: true, blank_count: 0, ...x });
const field = { key: 'place', label: 'Place of signing', blank: true, value: '' };
const pack = (x) => ({
  compiled: true, compiled_at: '2026-12-23T08:00:00Z', stale: [], covers: [{ no: 1, name: 'Technical', folder: '01_Technical' }], covers_assumed: false, covers_source: null,
  items: [item({ id: 'aff', title: 'Affidavit', state: 'needs_you', needs: ['notary'], fields: [field], blank_count: 1 })],
  checks: [{ id: 'blanks', severity: 'blocker', title: '1 blank to fill', detail: '', how_to_fix: '', citation: null }],
  ready: false, ready_count: 0, total_count: 1, blank_count: 1, options: { jv: false, mse_claim: false }, ...x,
});
const boq = {
  items: ['a', 'b'].map((id, n) => ({ id, item_no: String(n + 1), description: `Work ${id}`, unit: 'cum', quantity: 10, estimated_rate: 100, quoted_rate: null, quoted_amount: null })), pricing: {},
  price: { basis: 'item', missing: ['a', 'b'], zero: [], complete: false, quoted: null, estimate: '2000.00', estimate_from: 'boq', gst: { mode: null, stated: null }, low_bid: null, break_even: null },
};

beforeEach(() => {
  vi.spyOn(api, 'getCredits').mockResolvedValue({ balance: 10 });
  vi.spyOn(api, 'listGeneratedDocuments').mockResolvedValue([]);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('fills a blank in place and shows the new state everywhere', async () => {
  vi.spyOn(api, 'getBidPack').mockResolvedValue(pack());
  const save = vi.spyOn(api, 'updateBidPack').mockResolvedValue(pack({
    items: [item({ id: 'aff', title: 'Affidavit', state: 'needs_other', who: 'a notary', needs: ['notary'], fields: [{ ...field, blank: false, value: 'Nagpur' }] })], blank_count: 0,
  }));
  const user = userEvent.setup();
  renderWithProviders(<BidFileTab t={t} />);
  expect(await screen.findByText('1 to fix')).toBeInTheDocument();
  await user.click(screen.getByRole('button', { name: /Affidavit/ }));
  await user.type(screen.getByLabelText('Place of signing'), 'Nagpur');
  await user.click(screen.getByRole('button', { name: 'Save' }));
  expect(save).toHaveBeenCalledWith('t1', { answers: { place: 'Nagpur' } });
  expect(await screen.findByText('Needs a notary')).toBeInTheDocument();
  expect(screen.queryByText('Ready to submit')).toBeNull();
});

it('lets the user settle a paper the tender may not ask for', async () => {
  const unsure = item({ id: 'doc-epf', kind: 'paper', title: 'EPF and ESIC registration', state: 'check_need', has_document: false, source: { page: 7, quote: 'Bidders must have valid EPF registration.', filename: 'nit.pdf', openable: false } });
  vi.spyOn(api, 'getBidPack').mockResolvedValue(pack({ items: [unsure] }));
  const save = vi.spyOn(api, 'updateBidPack').mockResolvedValue(pack({ items: [unsure] }));
  const user = userEvent.setup();
  renderWithProviders(<BidFileTab t={t} />);
  await user.click(await screen.findByRole('button', { name: /EPF and ESIC registration.*Check if needed/ }));
  expect(screen.getByText(/Bidders must have valid EPF registration/)).toBeInTheDocument();
  await user.click(screen.getByRole('button', { name: 'It is needed' }));
  expect(save).toHaveBeenCalledWith('t1', { needed: { 'doc-epf': true } });
  await user.click(screen.getByRole('button', { name: 'Not needed' }));
  expect(save).toHaveBeenCalledWith('t1', { left_out: { 'doc-epf': '' } });
});

const line = (n, page, x) => ({ id: `l${n}`, title: `Ask ${n}`, text: `Bidder shall enclose paper ${n}.`, choice: null, source: { page, quote: `paper ${n}`, filename: 'nit.pdf', openable: false }, ...x });

it('shows the lines without a paper by page, and remembers what the user says', async () => {
  const open = pack({ lines: [line(1, 4), line(2, 4), line(3, 9)], reviewed: false });
  vi.spyOn(api, 'getBidPack').mockResolvedValue(open);
  const save = vi.spyOn(api, 'updateBidPack').mockResolvedValue({ ...open, lines: [line(1, 4, { choice: 'paper' }), line(2, 4), line(3, 9)] });
  const user = userEvent.setup();
  renderWithProviders(<BidFileTab t={t} />);
  const panel = await screen.findByRole('region', { name: 'Lines we did not turn into a paper' });
  expect(within(panel).getByText('3 to read')).toBeInTheDocument();
  expect(within(panel).getByText('Page 4')).toBeInTheDocument();
  expect(within(panel).getByText('Bidder shall enclose paper 3.')).toBeInTheDocument();
  await user.click(within(panel).getByRole('button', { name: 'Add as a paper: Ask 1' }));
  expect(save).toHaveBeenLastCalledWith('t1', { lines: { l1: 'paper' } });
  expect(await within(panel).findByText('2 to read')).toBeInTheDocument();
  await user.click(within(panel).getByRole('button', { name: 'Not needed: Ask 2' }));
  expect(save).toHaveBeenLastCalledWith('t1', { lines: { l2: 'not_needed' } });
  await user.click(within(panel).getByText('1 settled'));
  await user.click(within(panel).getByRole('button', { name: 'Undo: Ask 1' }));
  expect(save).toHaveBeenLastCalledWith('t1', { lines: { l1: null } });
});

it('keeps a long list of lines short until asked', async () => {
  vi.spyOn(api, 'getBidPack').mockResolvedValue(pack({ lines: Array.from({ length: 12 }, (_, n) => line(n + 1, n + 1)), reviewed: false }));
  renderWithProviders(<BidFileTab t={t} />);
  const panel = await screen.findByRole('region', { name: 'Lines we did not turn into a paper' });
  expect(within(panel).queryByText('Bidder shall enclose paper 12.')).toBeNull();
  await userEvent.click(within(panel).getByRole('button', { name: 'Show all 12' }));
  expect(within(panel).getByText('Bidder shall enclose paper 12.')).toBeInTheDocument();
});

it('names the pages we could not read, and lets the user say they read them', async () => {
  const unread = { id: 'pages-1', files: [{ doc_id: 'd', filename: 'nit.pdf', pages: '3–5', count: 3 }], read: false };
  vi.spyOn(api, 'getBidPack').mockResolvedValue(pack({ lines: [], unread, reviewed: false }));
  const save = vi.spyOn(api, 'updateBidPack').mockResolvedValue(pack({ lines: [], unread: { ...unread, read: true }, reviewed: true }));
  renderWithProviders(<BidFileTab t={t} />);
  expect(await screen.findByText(/nit\.pdf, pages 3–5/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole('button', { name: 'I have read them' }));
  expect(save).toHaveBeenCalledWith('t1', { lines: { 'pages-1': 'read' } });
  await waitFor(() => expect(screen.queryByText(/nit\.pdf, pages 3–5/)).toBeNull());
});

it('does not say "Ready to submit" while lines are unread', async () => {
  vi.spyOn(api, 'getBidPack').mockResolvedValue(pack({ checks: [], ready: true, lines: [line(1, 4)], reviewed: false }));
  renderWithProviders(<BidFileTab t={t} />);
  expect(await screen.findByText('Read the lines below')).toBeInTheDocument();
  expect(screen.queryByText('Ready to submit')).toBeNull();
  expect(screen.queryByText(/Nothing we can check blocks/)).toBeNull();
});

const check = (x) => ({ severity: 'warning', title: 'Check', detail: '', how_to_fix: '', citation: null, item_ids: [], holds: true, settle: 'I have checked this', settled: false, mark: 'm1', ...x });

it('holds "Ready to submit" until every open check is settled, and gives a way to settle each', async () => {
  const emd = check({ id: 'emd', title: 'The amount of the EMD is not known', settle: 'I have arranged the EMD' });
  const epf = check({ id: 'unsure.doc-epf', title: 'Check if this is needed: EPF', settle: '', item_ids: ['doc-epf'] });
  const save = vi.spyOn(api, 'updateBidPack').mockResolvedValue(pack({ checks: [{ ...emd, holds: false, settled: true }, epf], ready: false }));
  vi.spyOn(api, 'getBidPack').mockResolvedValue(pack({ checks: [emd, epf], ready: false }));
  const user = userEvent.setup();
  renderWithProviders(<BidFileTab t={t} />);
  const panel = await screen.findByRole('region', { name: 'Rejection check' });
  expect(within(panel).getByText('2 to check')).toBeInTheDocument();
  await user.click(within(panel).getByRole('button', { name: /I have arranged the EMD/ }));
  expect(save).toHaveBeenLastCalledWith('t1', { checked: { emd: 'm1' } });
  expect(await within(panel).findByText('1 to check')).toBeInTheDocument();
  await user.click(within(panel).getByRole('button', { name: /^It is needed/ }));
  expect(save).toHaveBeenLastCalledWith('t1', { needed: { 'doc-epf': true } });
  await user.click(within(panel).getByRole('button', { name: /^Not needed/ }));
  expect(save).toHaveBeenLastCalledWith('t1', { left_out: { 'doc-epf': '' } });
  await user.click(within(panel).getByText('1 point checked by you'));
  await user.click(within(panel).getByRole('button', { name: /^Undo/ }));
  expect(save).toHaveBeenLastCalledWith('t1', { checked: { emd: null } });
  expect(screen.queryByText('Ready to submit')).toBeNull();
});

it('says "Ready to submit" when only settled checks are left', async () => {
  vi.spyOn(api, 'getBidPack').mockResolvedValue(pack({ checks: [check({ id: 'dsc', holds: false, settled: true })], ready: true, reviewed: true }));
  renderWithProviders(<BidFileTab t={t} />);
  expect(await screen.findByText('Ready to submit')).toBeInTheDocument();
});

it('names the cover a line was really added to', async () => {
  const covers = [{ no: 1, name: 'Technical', folder: '01' }, { no: 2, name: 'Financial', folder: '02' }];
  vi.spyOn(api, 'getBidPack').mockResolvedValue(pack({ covers, lines: [line(1, 4)], reviewed: false }));
  vi.spyOn(api, 'updateBidPack').mockResolvedValue(pack({ covers, items: [item({ id: 'line-l1', title: 'Rate break-up', cover: 2 })], lines: [line(1, 4, { choice: 'paper' })] }));
  renderWithProviders(<BidFileTab t={t} />);
  await userEvent.click(await screen.findByRole('button', { name: 'Add as a paper: Ask 1' }));
  expect(await screen.findByText('Added to Cover 2, Financial. Upload it there.')).toBeInTheDocument();
});

it('offers a free update when the tender changed', async () => {
  vi.spyOn(api, 'getBidPack').mockResolvedValue(pack({ stale: ['A corrigendum changed the tender'] }));
  const make = vi.spyOn(api, 'compileBid').mockResolvedValue({});
  renderWithProviders(<BidFileTab t={t} />);
  const note = (await screen.findByText(/A corrigendum changed the tender/)).closest('.notice');
  await userEvent.click(within(note).getByRole('button', { name: 'Update free' }));
  expect(make).toHaveBeenCalled();
});

it('never shows the department rate as the user’s own, and saves only what was typed', async () => {
  vi.spyOn(api, 'getBOQ').mockResolvedValue(boq);
  const save = vi.spyOn(api, 'updateBOQRates').mockResolvedValue(boq);
  const user = userEvent.setup();
  renderWithProviders(<BoqTab t={t} />);
  const first = await screen.findByLabelText('Your rate for item 1');
  expect(first).toHaveValue('');
  await user.type(first, '1,250.5{Enter}');
  expect(screen.getByLabelText('Your rate for item 2')).toHaveFocus();
  await waitFor(() => expect(save).toHaveBeenCalledWith('t1', [{ item_id: 'a', quoted_rate: '1250.5' }]), { timeout: 3000 });
});

it('keeps the last rate when the user leaves the tab at once', async () => {
  vi.spyOn(api, 'getBOQ').mockResolvedValue(boq);
  const save = vi.spyOn(api, 'updateBOQRates').mockResolvedValue(boq);
  const view = renderWithProviders(<BoqTab t={t} />);
  await userEvent.type(await screen.findByLabelText('Your rate for item 2'), '7');
  view.unmount();
  await waitFor(() => expect(save).toHaveBeenCalledWith('t1', [{ item_id: 'b', quoted_rate: '7' }]));
});

it('goes to the next rate on Enter in every language of the app', async () => {
  vi.spyOn(api, 'getBOQ').mockResolvedValue(boq);
  speak(hi);
  renderWithProviders(<BoqTab t={t} />);
  const [first, second] = await waitFor(() => { const x = document.querySelectorAll('.rate-input'); expect(x).toHaveLength(2); return x; });
  first.focus();
  await userEvent.keyboard('{Enter}');
  expect(second).toHaveFocus();
  speak(null);
});
