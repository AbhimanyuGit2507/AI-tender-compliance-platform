import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import { NotEnoughCreditsDialog } from '../../app/AppShell';
import { api } from '../../services/api';
import { SaveSearchDialog, SavedSearches } from './SavedSearches';

vi.mock('../../data/phase2', () => ({
  useSavedSearches: () => ({ data: [{ id: '1', name: 'Roads', filters: {}, email_digest: true }] }),
  useSaveSearch: () => ({ mutate: vi.fn(), isPending: false }),
  useUpdateSearch: () => ({ mutate: vi.fn() }),
  useDeleteSearch: () => ({ mutate: vi.fn() }),
}));

const DIGEST = /Morning email digest \(included with any credit pack\)/;

afterEach(() => vi.unstubAllGlobals());

describe('saved search digest', () => {
  it('says the digest needs a credit pack when saving', () => {
    renderWithProviders(<SaveSearchDialog filters={{}} onClose={() => {}} />);
    expect(screen.getByRole('checkbox', { name: DIGEST })).toBeChecked();
  });

  it('says the same where the toggle is managed', async () => {
    renderWithProviders(<SavedSearches current={{}} onApply={() => {}} />);
    await userEvent.click(screen.getByRole('button', { name: /manage/i }));
    expect(screen.getByText(DIGEST)).toBeInTheDocument();
  });
});

describe('free live-tender imports used up', () => {
  const detail = { code: 'import_trial_used', message: 'You have used your 3 free imports from live tenders.' };

  it('opens the recharge prompt', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify({ detail }), { status: 402 })));
    const onNeed = vi.fn();
    window.addEventListener('bidbharo:insufficient-credits', onNeed);
    await expect(api.importDiscoveryTender('T1')).rejects.toMatchObject({ code: 'import_trial_used' });
    window.removeEventListener('bidbharo:insufficient-credits', onNeed);
    expect(onNeed).toHaveBeenCalledOnce();
  });

  it('explains the limit instead of saying credits are short', () => {
    renderWithProviders(<NotEnoughCreditsDialog need={detail} onClose={() => {}} />);
    expect(screen.getByRole('dialog', { name: 'Free imports used up' })).toBeInTheDocument();
    expect(screen.getByText(detail.message)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Buy credits' })).toBeInTheDocument();
  });
});
