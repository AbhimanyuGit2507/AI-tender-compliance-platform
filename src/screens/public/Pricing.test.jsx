import { screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import Pricing from './Pricing';

const auth = vi.hoisted(() => ({ isAuthenticated: true }));
const plans = vi.hoisted(() => ({ list: [] }));
const useCredits = vi.hoisted(() => vi.fn());
vi.mock('../../context/AuthContext', () => ({ useAuth: () => auth }));
vi.mock('./PublicLayout', () => ({ default: ({ children }) => <main>{children}</main>, SUPPORT_EMAIL: 's@x.in' }));
vi.mock('../../data/hooks', () => ({
  DEFAULT_COSTS: { read: 15, eligibility: 25, bid_file: 60, question: 1 },
  LANGUAGE_COSTS: { language: 3, read: 18, eligibility: 30, bid_file: 72 },
  usePlans: () => ({ data: plans.list }),
  useCredits: (opts) => useCredits(opts),
}));

const costCell = (what) => within(screen.getByRole('row', { name: new RegExp(what, 'i') })).getAllByRole('cell')[0];

describe('Pricing costs', () => {
  beforeEach(() => useCredits.mockReset());

  it('reads step costs from the API', () => {
    auth.isAuthenticated = true;
    useCredits.mockReturnValue({ data: { costs: { read: 40, eligibility: 70, bid_file: 120, question: 2 } } });
    renderWithProviders(<Pricing />, { route: '/pricing' });
    expect(costCell('read a tender')).toHaveTextContent('40 credits');
    expect(costCell('check eligibility')).toHaveTextContent('70 credits');
    expect(costCell('make the bid file')).toHaveTextContent('120 credits');
    expect(costCell('ask a question')).toHaveTextContent('2 credits');
  });

  it('lists the packs for Indian languages apart from the usual ones, and only when they are on sale', () => {
    auth.isAuthenticated = false;
    useCredits.mockReturnValue({ data: undefined });
    plans.list = [{ tier_id: 'a', name: 'Usual Pack', price_inr: 199, credits: 100 }];
    const { unmount } = renderWithProviders(<Pricing />, { route: '/pricing' });
    expect(screen.queryByRole('heading', { name: 'Tenders in Indian languages' })).toBeNull();
    unmount();
    plans.list = [...plans.list, { tier_id: 'b', name: 'Language Pack', price_inr: 239, credits: 120, language_pack: true }];
    renderWithProviders(<Pricing />, { route: '/pricing' });
    const usual = within(screen.getByRole('region', { name: 'Credit packs' }));
    const language = within(screen.getByRole('region', { name: 'Tenders in Indian languages' }));
    expect(usual.queryByText('Language Pack')).toBeNull();
    expect(language.queryByText('Usual Pack')).toBeNull();
    expect(language.getByText('₹239')).toBeInTheDocument();
    expect(language.getByText(/18 credits to read, 30 to check eligibility and 72 for/)).toBeInTheDocument();
    plans.list = [];
  });

  it('does not call the signed-in credits API for guests and falls back to the defaults', () => {
    auth.isAuthenticated = false;
    useCredits.mockReturnValue({ data: undefined });
    renderWithProviders(<Pricing />, { route: '/pricing' });
    expect(useCredits).toHaveBeenCalledWith({ enabled: false });
    expect(costCell('check eligibility')).toHaveTextContent('25 credits');
  });
});
