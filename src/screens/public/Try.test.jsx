import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import Try from './Try';

const api = vi.hoisted(() => ({ getTrialStatus: vi.fn(), submitGuestTrial: vi.fn() }));
vi.mock('../../services/api', () => ({ default: api }));
vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({ isAuthenticated: false, sendOtp: vi.fn(), verifyOtp: vi.fn(), refreshUser: vi.fn() }),
}));
vi.mock('./PublicLayout', () => ({ default: ({ children }) => <main>{children}</main> }));

const READ = {
  tender_id: 't1', anon_session_id: 'anon', filename: 'nit.pdf', summary: 'Hospital block.',
  authority: 'PWD Bihar', tender_ref: 'PWD/114', emd_amount: 850000,
  requirements: [{ text: 'Turnover of Rs 8 crore', page: 12 }], key_risks: ['LD at 10 percent'],
};

describe('Try', () => {
  beforeEach(() => {
    api.getTrialStatus.mockReset().mockResolvedValue({ available: true });
    api.submitGuestTrial.mockReset().mockResolvedValue(READ);
  });

  it('explains the three steps before a file is chosen', async () => {
    renderWithProviders(<Try />, { route: '/try' });
    expect(await screen.findByRole('list', { name: /how the free check works/i })).toBeInTheDocument();
  });

  it('shows the read on screen and gates only the download', async () => {
    renderWithProviders(<Try />, { route: '/try' });
    await screen.findByText(/one free tender read/i);
    const file = new File(['%PDF-1.4 x'], 'nit.pdf', { type: 'application/pdf' });
    await userEvent.upload(document.querySelector('input[type=file]'), file);
    await userEvent.click(await screen.findByRole('button', { name: /read this tender/i }));
    expect(await screen.findByText('Turnover of Rs 8 crore')).toBeInTheDocument();
    expect(screen.getByText('PWD Bihar')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /download brief/i })).toBeInTheDocument();
  });
});
