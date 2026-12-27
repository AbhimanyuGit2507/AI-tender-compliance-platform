import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ToastProvider } from '../../ui';
import api from '../../services/api';
import { NextActionButton } from '../shared/TenderBits';
import { EligibilityTab } from './EligibilityTab';
import { OverviewTab } from './OverviewTab';
import { toTender } from '../../data/tender';

const EMPTY = { ready: false, missing: ['turnover', 'works', 'net_worth'], waiting: [] };
const FULL = { ready: true, missing: [], waiting: [] };
const COSTS = { read: 15, eligibility: 25, bid_file: 60, question: 1, documents: 10 };
let papers;
let requests;

const tender = (over = {}) => ({
  ...toTender({
    id: 't1', title: 'Road work', status: 'ready', unlocked_stages: ['read'], costs: COSTS, bid_stage: 'new', summary: {}, requirements_count: 1,
    documents: [{ id: 'd1', filename: 'nit.pdf', status: 'done', category: 'nit' }], ...over,
  }),
  documents: [{ id: 'd1', filename: 'nit.pdf', status: 'done', category: 'nit' }],
});

function Where() {
  const l = useLocation();
  return <output data-testid="at">{l.pathname}{l.state?.ask ? ` ask:${l.state.ask}` : ''}</output>;
}
const show = (ui) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter><ToastProvider><Routes><Route path="*" element={ui} /></Routes><Where /></ToastProvider></MemoryRouter>
  </QueryClientProvider>,
);

beforeEach(() => {
  papers = EMPTY;
  requests = {};
  vi.spyOn(api, 'getCredits').mockResolvedValue({ available_credits: 100, costs: COSTS });
  vi.spyOn(api, 'getComplianceMatrix').mockResolvedValue([]);
  vi.spyOn(api, 'request').mockImplementation(async (path) => {
    if (path.endsWith('papers-for-stages')) return { eligibility: papers, bid_file: papers };
    const hit = Object.keys(requests).find((k) => path.includes(k));
    return hit ? requests[hit] : null;
  });
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

describe('spending credits from the button in the header', () => {
  it('says what it costs and that the company details are empty before anything is sent', async () => {
    const check = vi.spyOn(api, 'runComplianceCheck').mockResolvedValue({ ok: true });
    show(<NextActionButton tender={tender()} />);
    await userEvent.click(await screen.findByRole('button', { name: /Check eligibility/ }));
    expect(await screen.findByText('Check eligibility for 25 credits?')).toBeInTheDocument();
    expect(await screen.findByText('Your company details are still empty')).toBeInTheDocument();
    expect(screen.getByText('You have 100 credits. After this you have 75 credits.')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: 'Add company details' })).toHaveAttribute('href', '/company/finances');
    expect(check).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: /Check anyway/ }));
    await waitFor(() => expect(check).toHaveBeenCalledWith('t1', true));
    await waitFor(() => expect(screen.getByTestId('at')).toHaveTextContent('/tenders/t1/eligibility'));
  });

  it('asks before the bid file too, and does not send "anyway" when the details are there', async () => {
    papers = FULL;
    const make = vi.spyOn(api, 'compileBid').mockResolvedValue({});
    show(<NextActionButton tender={tender({ unlocked_stages: ['read', 'eligibility'], closing_at: '2025-01-18T14:00:00+05:30' })} />);
    await userEvent.click(await screen.findByRole('button', { name: /Make bid file/ }));
    expect(await screen.findByText('Make the bid file for 60 credits?')).toBeInTheDocument();
    expect(screen.getByText(/The last date for this tender has passed: 18 Jan/)).toBeInTheDocument();
    expect(make).not.toHaveBeenCalled();
    expect(screen.queryByText('Your company details are still empty')).toBeNull();
    const go = screen.getAllByRole('button', { name: /Make bid file/ }).at(-1);
    await userEvent.click(go);
    await waitFor(() => expect(make).toHaveBeenCalledWith('t1', 'all', {}, false));
  });
});

it('the Eligibility tab warns on the page that asks for the credits', async () => {
  papers = { ready: false, missing: ['turnover'], waiting: ['turnover'] };
  show(<EligibilityTab t={tender()} />);
  expect(await screen.findByText('Your company details are waiting for your yes')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Confirm details' })).toHaveAttribute('href', '/company/documents');
  expect(screen.getByRole('button', { name: /Check anyway/ })).toBeInTheDocument();
});

describe('overview', () => {
  it('hands a question to Ask, and finds words for free', async () => {
    requests = { '/suggestions': ['Is there a pre-bid meeting?'], '/find': { items: [{ page_number: 9, snippet: 'The security deposit shall be Rs. 3 lakh' }], more: false } };
    show(<OverviewTab t={tender()} />);
    const box = screen.getByLabelText('Your question, or words to find');
    await userEvent.type(box, 'security deposit');
    await userEvent.click(screen.getByRole('button', { name: /Find in pages/ }));
    expect(await screen.findByText('1 place with “security deposit”')).toBeInTheDocument();
    expect(screen.getByText('security deposit', { selector: 'mark' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /^Ask/ }));
    expect(screen.getByTestId('at')).toHaveTextContent('/tenders/t1/ask ask:security deposit');
  });

  it('shows the notice’s own words, and offers a free search for what an older read missed', async () => {
    requests = { 'look-again': { filled: ['bid_validity_days'] } };
    show(<OverviewTab t={tender({ emd_inr: 100000, summary: { stated: { pbg_percent: 'Rs. 3,00,000/-' } } })} />);
    expect(screen.getByText('Rs. 3,00,000/-')).toBeInTheDocument();
    expect(screen.queryByText('Not found in document')).toBeNull();
    const gaps = screen.getByRole('region', { name: 'What we didn’t find' });
    expect(gaps).toHaveTextContent('Bid valid for');
    expect(gaps).not.toHaveTextContent('Performance security');
    expect(gaps).not.toHaveTextContent('EMD');
    await userEvent.click(screen.getByRole('button', { name: /Search every page/ }));
    expect(await screen.findByText('Found 1 more. They are filled in now.')).toBeInTheDocument();
    expect(api.request).toHaveBeenCalledWith('/api/tenders/t1/look-again', { method: 'POST' });
  });
});
