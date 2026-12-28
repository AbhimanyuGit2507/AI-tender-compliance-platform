import { act, fireEvent, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../test/render';
import api from '../services/api';
import Billing from './Billing';

const checkout = vi.fn();
vi.mock('../services/razorpay', () => ({ startRazorpayCheckout: (opts) => checkout(opts) }));
vi.mock('../context/AuthContext', () => ({ useAuth: () => ({ user: { email: 'a@b.in' }, refreshUser: () => {} }) }));
vi.mock('../data/company', () => ({ useInvoice: () => ({ data: null }) }));
vi.mock('../data/hooks', () => {
  const costs = { read: 15, eligibility: 25, bid_file: 60, question: 1 };
  return {
    DEFAULT_COSTS: costs,
    invalidateBilling: () => {},
    useCredits: () => ({ data: { balance: 10, costs, dailyFreeAvailable: false } }),
    usePlans: () => ({ data: [{ tier_id: 'p1', name: 'Starter', credits: 100, price_inr: 249 }] }),
    useLedger: () => ({ data: { items: [], total: 0 } }),
    useWallet: () => ({ data: { invoices: [] } }),
    useVault: () => ({ data: {} }),
    useTender: (id) => ({ data: id === 't1' ? { id: 't1', title: 'Road work' } : undefined }),
  };
});

const route = '/billing?next=%2Ftenders%2Ft1%2Feligibility&action=eligibility';

describe('Billing resume after 402', () => {
  beforeEach(() => {
    checkout.mockReset();
    vi.stubGlobal('fetch', vi.fn());
  });

  it('says what the credits are for before payment', () => {
    renderWithProviders(<Billing />, { route });
    expect(screen.getByText(/you need 25 credits to check eligibility/i)).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /back to road work/i })).toBeNull();
  });

  it('shows the return link after a successful payment and does not auto-charge', async () => {
    checkout.mockImplementation((o) => o.onSuccess({ creditsAdded: 100 }));
    renderWithProviders(<Billing />, { route });
    await userEvent.click(screen.getByRole('button', { name: /pay/i }));
    const link = await screen.findByRole('link', { name: /back to road work: check eligibility/i });
    expect(link).toHaveAttribute('href', '/tenders/t1/eligibility?run=eligibility');
    expect(fetch).not.toHaveBeenCalled();
  });

  it('says nothing was charged when the payment never started, and not when it may have been', async () => {
    checkout.mockImplementation((o) => o.onError('Payments are off.', { opened: false }));
    renderWithProviders(<Billing />, { route });
    await userEvent.click(screen.getByRole('button', { name: /pay/i }));
    expect(await screen.findByText(/nothing was charged/i)).toBeInTheDocument();
    checkout.mockImplementation((o) => o.onError('The bank declined it.'));
    await userEvent.click(screen.getByRole('button', { name: /pay/i }));
    expect(await screen.findByText(/if money left your account/i)).toBeInTheDocument();
    expect(screen.queryByText(/nothing was charged/i)).toBeNull();
  });

  it('notices money that arrived by itself after the bank failed or the window was closed', async () => {
    vi.useFakeTimers();
    try {
      const look = vi.spyOn(api, 'checkOpenOrders').mockResolvedValue({ credited: 0, credit_balance: 110 });
      for (const end of [(o) => o.onDismiss(), (o) => o.onError('Verification failed.')]) {
        look.mockClear();
        checkout.mockImplementation(end);
        const { unmount } = renderWithProviders(<Billing />, { route });
        fireEvent.click(screen.getByRole('button', { name: /pay/i }));
        await act(() => vi.advanceTimersByTimeAsync(4000));
        expect(look).toHaveBeenCalledTimes(1);
        expect(screen.getByRole('link', { name: /back to road work: check eligibility/i })).toBeInTheDocument();
        await act(() => vi.advanceTimersByTimeAsync(100000));
        expect(look).toHaveBeenCalledTimes(1);
        unmount();
      }
    } finally { vi.useRealTimers(); }
  });

  it('ignores an unsafe next', () => {
    renderWithProviders(<Billing />, { route: '/billing?next=%2F%2Fevil.com&action=read' });
    expect(screen.queryByText(/you need/i)).toBeNull();
  });
});
