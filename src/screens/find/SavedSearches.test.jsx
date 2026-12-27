import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import { NotEnoughCreditsDialog } from '../../app/AppShell';
import { api } from '../../services/api';
import { SavedSearches } from './SavedSearches';

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('alerts above the list', () => {
  it('put an alert’s words into the search box', async () => {
    vi.spyOn(api, 'listSavedSearches').mockResolvedValue([{ id: '1', name: 'Roads', filters: { words: 'road, culvert', state: 'goa' }, new_count: 3 }]);
    const onApply = vi.fn();
    renderWithProviders(<SavedSearches current={{}} onApply={onApply} />);
    await userEvent.click(await screen.findByRole('button', { name: /Roads 3 new/ }));
    expect(onApply).toHaveBeenCalledWith(expect.objectContaining({ q: 'road or culvert', state: 'goa' }));
    expect(screen.getByRole('link', { name: 'Manage alerts' })).toHaveAttribute('href', '/alerts');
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
