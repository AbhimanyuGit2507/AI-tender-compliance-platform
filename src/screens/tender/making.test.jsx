import { screen, waitFor } from '@testing-library/react';
import { QueryClient } from '@tanstack/react-query';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import { api } from '../../services/api';
import { toTender } from '../../data/tender';
import { BidFileTab } from './BidFileTab';
import { EligibilityTab } from './EligibilityTab';
import { OverviewTab } from './OverviewTab';

const tender = (stages) => toTender({ id: 't1', title: 'Road work', status: 'ready', unlocked_stages: stages, bid_stage: 'new', summary: {}, requirements_count: 1 });
const LIVE = { stage: 'forms', percent: 40, elapsed_seconds: 20 };
let work;

beforeEach(() => {
  vi.spyOn(api, 'getCredits').mockResolvedValue({ available_credits: 100, costs: { eligibility: 25, bid_file: 60 } });
  vi.spyOn(api, 'getTenderWork').mockImplementation(async () => work);
  vi.spyOn(api, 'request').mockResolvedValue({ eligibility: { ready: true }, bid_file: { ready: true } });
});
afterEach(() => vi.restoreAllMocks());

it('after a reload shows the bid file that is still being made, not a second pay button', async () => {
  work = { read: null, bid_file: LIVE };
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const stale = vi.spyOn(qc, 'invalidateQueries');
  renderWithProviders(<BidFileTab t={tender(['read', 'eligibility'])} />, { queryClient: qc });
  expect(await screen.findByRole('progressbar')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /make bid file/i })).toBeNull();
  work = { read: null, bid_file: null };
  await qc.refetchQueries({ queryKey: ['work', 't1'] });
  expect(await screen.findByRole('button', { name: /make bid file/i })).toBeInTheDocument();
  await waitFor(() => expect(stale).toHaveBeenCalledWith({ queryKey: ['tender', 't1'] }));
});

it('does the same for an eligibility check', async () => {
  work = { read: null, bid_file: null, eligibility: LIVE };
  renderWithProviders(<EligibilityTab t={tender(['read'])} />);
  expect(await screen.findByText(/Checking every clause/)).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /check eligibility/i })).toBeNull();
});

it('names the EMD and the fee to the rupee: that is what has to be paid', () => {
  renderWithProviders(<OverviewTab t={{ ...tender(['read']), emd: 368450, summary: { tender_fee_inr: 112100 } }} />);
  expect(screen.getByText('₹3,68,450')).toBeInTheDocument();
  expect(screen.getByText('₹1,12,100')).toBeInTheDocument();
});
