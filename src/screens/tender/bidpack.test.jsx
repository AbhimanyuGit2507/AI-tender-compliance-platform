import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { cleanup, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { renderWithProviders } from '../../test/render';
import api from '../../services/api';
import { BidFileTab } from './BidFileTab';
import { BoqTab } from './BoqTab';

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
