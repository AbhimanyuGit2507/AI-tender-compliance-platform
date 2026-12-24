import { fireEvent, screen, waitFor } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import Explore from './Explore';

const mockGetPublicFeed = vi.fn();
vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({ isAuthenticated: false, isLoading: false, refreshUser: vi.fn() }),
}));
vi.mock('./PublicLayout', () => ({
  default: ({ children }) => <main>{children}</main>,
}));
vi.mock('../../services/api', () => ({
  default: {
    getPublicDiscoveryFeed: (...args) => mockGetPublicFeed(...args),
    login: vi.fn(),
    register: vi.fn(),
    loginWithGoogle: vi.fn(),
  },
}));

describe('Public Explore tender discovery', () => {
  it('says the feed is off instead of “no matches”', async () => {
    mockGetPublicFeed.mockResolvedValue({ total_count: 0, page: 1, has_more: false, feed: [], feed_connected: false });
    renderWithProviders(<Explore />, { route: '/explore' });
    expect(await screen.findByText('Live tenders aren’t connected yet')).toBeInTheDocument();
    expect(screen.queryByText(/no open tenders match/i)).toBeNull();
  });

  it('lists live tenders for guests and opens Google/email sign-in modal on Read tender', async () => {
    mockGetPublicFeed.mockResolvedValue({
      total_count: 1,
      page: 1,
      has_more: false,
      max_guest_page: 5,
      cached_fallback: false,
      feed: [
        {
          external_id: 'TPUB123',
          title: 'Two-Lane Highway Widening Package',
          authority: 'NHAI',
          portal: 'CPPP',
          portal_tender_id: 'NHAI/2026/01',
          category: 'works',
          state: 'maharashtra',
          district: 'pune',
          estimated_value_inr: 50000000,
          emd_inr: 500000,
          closing_at: '2027-02-01T12:00:00Z',
          status: 'active',
          source_url: 'https://indiatendersregister.com/t/TPUB123',
        },
      ],
    });

    renderWithProviders(<Explore />, { route: '/explore' });

    await waitFor(() => {
      expect(screen.getByText('Two-Lane Highway Widening Package')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /read tender/i }));

    expect(screen.getByRole('dialog')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /continue with google/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/email address/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/^password$/i)).toBeInTheDocument();
  });
});

