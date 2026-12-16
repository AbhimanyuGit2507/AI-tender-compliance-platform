import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import { api } from '../../services/api';
import TenderListing from './TenderListing';
import Find from '../Find';

const listing = {
  irn: 'T1',
  title: 'Resurfacing of Karve road',
  description: 'Resurfacing of 4 km of road with BC layer.',
  buyer: { chain: ['PWD', 'Pune Division'] },
  value_inr: 2000000,
  emd_inr: 20000,
  dates: {},
  documents: [{ id: 7, name: 'Notice of Tender.pdf', kind: 'nit', size_bytes: 257400 }],
  qualification: { verdict: 'NEEDS_PROFILE' },
  documents_unlocked: false,
  documents_cost: 10,
  read_cost: 15,
  tender_id: null,
};

let download;
let analyse;

function show(data = listing) {
  vi.spyOn(api, 'getDiscoveryTender').mockResolvedValue(data);
  return renderWithProviders(
    <Routes><Route path="/find/:irn" element={<TenderListing />} /></Routes>,
    { route: '/find/T1' },
  );
}

beforeEach(() => {
  download = vi.spyOn(api, 'downloadTenderFile').mockResolvedValue({});
  analyse = vi.spyOn(api, 'importDiscoveryTender').mockResolvedValue({ tender_id: 'x', status: 'processing' });
  vi.spyOn(api, 'getCredits').mockResolvedValue({ available_credits: 100 });
  vi.spyOn(api, 'listUnlockedTenders').mockResolvedValue({ tenders: [] });
});
afterEach(() => vi.restoreAllMocks());

describe('free tender page', () => {
  it('shows the description and documents without charging or analysing anything', async () => {
    show();
    expect(await screen.findByRole('heading', { name: listing.title })).toBeInTheDocument();
    expect(screen.getByText(listing.description)).toBeInTheDocument();
    expect(screen.getByText('Notice of Tender.pdf')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /download all.*10 credits/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /analyse with ai.*15 credits/i })).toBeInTheDocument();
    // Single files appear only once paid, so no small button ever spends credits.
    expect(screen.queryByRole('button', { name: 'Download Notice of Tender.pdf' })).not.toBeInTheDocument();
    expect(download).not.toHaveBeenCalled();
    expect(analyse).not.toHaveBeenCalled();
  });

  it('downloads every file when asked', async () => {
    show();
    await userEvent.click(await screen.findByRole('button', { name: /download all/i }));
    await waitFor(() => expect(download).toHaveBeenCalledWith('T1', null, 'T1-documents.zip', false));
    expect(analyse).not.toHaveBeenCalled();
  });

  it('offers single files and no new price once paid', async () => {
    show({ ...listing, documents_unlocked: true, read_cost: 5 });
    await userEvent.click(await screen.findByRole('button', { name: 'Download Notice of Tender.pdf' }));
    await waitFor(() => expect(download).toHaveBeenCalledWith('T1', 7, 'Notice of Tender.pdf', false));
    expect(screen.queryByRole('button', { name: /download all.*credits/i })).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /analyse with ai.*5 credits/i })).toBeInTheDocument();
  });

  it('asks before charging for an incomplete set', async () => {
    const detail = { code: 'partial_documents', message: 'The tender portal has released only 1 of 3 files.', missing: ['BOQ.xls'] };
    download.mockRejectedValueOnce(Object.assign(new Error(detail.message), { status: 409, code: detail.code, detail }));
    show();
    await userEvent.click(await screen.findByRole('button', { name: /download all/i }));
    expect(await screen.findByRole('dialog', { name: 'Some files are not available' })).toHaveTextContent('BOQ.xls');
    expect(download).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole('button', { name: /get the available files.*10 credits/i }));
    await waitFor(() => expect(download).toHaveBeenLastCalledWith('T1', null, 'T1-documents.zip', true));
  });

  it('offers no download while a paid analysis is still running', async () => {
    show({ ...listing, documents_analysing: true, tender_id: 'abc' });
    expect(await screen.findByText(/downloads open when/i)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /download all/i })).not.toBeInTheDocument();
  });

  it('links to the workspace tender instead of analysing twice', async () => {
    show({ ...listing, documents_unlocked: true, tender_id: 'abc' });
    expect(await screen.findByRole('link', { name: /open in my tenders/i })).toHaveAttribute('href', '/tenders/abc/overview');
    expect(screen.queryByRole('button', { name: /analyse with ai/i })).not.toBeInTheDocument();
  });
});

describe('find tenders row', () => {
  it('opens the free tender page instead of reading the tender', async () => {
    vi.spyOn(api, 'getDiscoveryFeed').mockResolvedValue({
      total_count: 1, page: 1, has_more: false, profile_complete: true,
      feed: [{ external_id: 'T1', title: 'Resurfacing of Karve road', qualification: {} }],
    });
    vi.spyOn(api, 'listSavedSearches').mockResolvedValue([]);
    renderWithProviders(<Find />, { route: '/find' });
    expect(await screen.findByRole('link', { name: 'View tender' })).toHaveAttribute('href', '/find/T1');
    expect(screen.queryByRole('button', { name: /read tender/i })).not.toBeInTheDocument();
  });
});
