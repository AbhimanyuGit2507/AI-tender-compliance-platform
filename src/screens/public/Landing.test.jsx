import { screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import Landing from './Landing';

const auth = vi.hoisted(() => ({ isAuthenticated: false }));
const useCredits = vi.hoisted(() => vi.fn());
vi.mock('../../context/AuthContext', () => ({ useAuth: () => auth }));
vi.mock('./PublicLayout', () => ({ default: ({ children }) => <main>{children}</main> }));
vi.mock('./HeroCarousel', () => ({ default: () => <div data-testid="carousel" /> }));
vi.mock('../../data/hooks', () => ({
  DEFAULT_COSTS: { read: 15, eligibility: 25, bid_file: 60, question: 1 },
  useCredits: (o) => useCredits(o),
}));

describe('Landing', () => {
  beforeEach(() => { auth.isAuthenticated = false; useCredits.mockReset(); useCredits.mockReturnValue({ data: undefined }); });

  it('has one h1, a hero carousel, and a 3-row sample sheet with the verdict', () => {
    renderWithProviders(<Landing />);
    expect(screen.getAllByRole('heading', { level: 1 })).toHaveLength(1);
    expect(screen.getAllByTestId('carousel').length).toBeGreaterThanOrEqual(1);
    const rows = within(screen.getByRole('figure')).getAllByRole('listitem');
    expect(rows).toHaveLength(3);
    expect(screen.getByText(/1 rule falls short/)).toBeInTheDocument();
  });

  it('upgraded copy: trust line, pricing heading, closing call to action', () => {
    renderWithProviders(<Landing />);
    expect(screen.getByText(/Reads NITs from CPPP, GeM, IREPS and state NIC portals/)).toBeInTheDocument();
    expect(screen.getByText(/Your papers stay private to your company/)).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Pay per tender. No subscription.' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: /Check it before you pay the tender fee/ })).toBeInTheDocument();
  });

  it('shows step prices from the API for signed-in users, defaults for guests', () => {
    renderWithProviders(<Landing />);
    expect(useCredits).toHaveBeenCalledWith({ enabled: false });
    expect(screen.getByText('Check eligibility', { selector: 'strong' }).parentElement).toHaveTextContent('25');
    auth.isAuthenticated = true;
    useCredits.mockReturnValue({ data: { costs: { read: 40, eligibility: 70, bid_file: 120, question: 2 } } });
    renderWithProviders(<Landing />);
    expect(screen.getAllByText('70').length).toBeGreaterThan(0);
  });

  it('hides the closing guest call to action once signed in', () => {
    auth.isAuthenticated = true;
    renderWithProviders(<Landing />);
    expect(screen.queryByRole('heading', { name: /pay the tender fee/ })).toBeNull();
  });
});
