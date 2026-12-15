import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import UnlockBrief from './UnlockBrief';

const api = vi.hoisted(() => ({ migrateGuestSession: vi.fn(), downloadTenderBrief: vi.fn() }));
const auth = vi.hoisted(() => ({ isAuthenticated: false, sendOtp: vi.fn(), verifyOtp: vi.fn(), refreshUser: vi.fn() }));
vi.mock('../../services/api', () => ({ default: api }));
vi.mock('../../context/AuthContext', () => ({ useAuth: () => auth }));

const props = { tenderId: 't1', anonSessionId: 'anon', title: 'Hospital block' };

describe('UnlockBrief', () => {
  beforeEach(() => {
    [...Object.values(api), auth.sendOtp, auth.verifyOtp, auth.refreshUser].forEach((f) => f.mockReset());
    auth.isAuthenticated = false;
    api.migrateGuestSession.mockResolvedValue({ primary_tender_id: 't1' });
    api.downloadTenderBrief.mockResolvedValue();
    auth.sendOtp.mockResolvedValue({});
    auth.verifyOtp.mockResolvedValue({});
  });

  it('email, code, then claims the tender and downloads the brief without leaving the page', async () => {
    renderWithProviders(<UnlockBrief {...props} />);
    expect(api.downloadTenderBrief).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole('button', { name: /download brief/i }));
    await userEvent.type(screen.getByLabelText(/where should we send/i), 'me@firm.in');
    await userEvent.click(screen.getByRole('button', { name: /send code/i }));
    expect(auth.sendOtp).toHaveBeenCalledWith('me@firm.in');
    await userEvent.type(screen.getByLabelText(/6-digit code/i), '123456');
    await userEvent.click(screen.getByRole('button', { name: /verify and download/i }));
    await waitFor(() => expect(api.downloadTenderBrief).toHaveBeenCalledWith('t1', 'BidBharo_brief_Hospital_block.docx'));
    expect(auth.verifyOtp).toHaveBeenCalledWith('me@firm.in', '123456', null, false, false);
    expect(api.migrateGuestSession).toHaveBeenCalledWith('t1', 'anon');
    expect(await screen.findByText(/your brief is downloading/i)).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /open this tender/i })).toHaveAttribute('href', '/tenders/t1/overview');
  });

  it('a wrong code shows the error and does not download', async () => {
    auth.verifyOtp.mockRejectedValue(new Error('Invalid or expired verification code'));
    renderWithProviders(<UnlockBrief {...props} />);
    await userEvent.click(screen.getByRole('button', { name: /download brief/i }));
    await userEvent.type(screen.getByLabelText(/where should we send/i), 'me@firm.in');
    await userEvent.click(screen.getByRole('button', { name: /send code/i }));
    await userEvent.type(screen.getByLabelText(/6-digit code/i), '000000');
    await userEvent.click(screen.getByRole('button', { name: /verify and download/i }));
    expect(await screen.findByText(/invalid or expired/i)).toBeInTheDocument();
    expect(api.downloadTenderBrief).not.toHaveBeenCalled();
  });

  it('offers Google when email codes are down', async () => {
    auth.sendOtp.mockRejectedValue(Object.assign(new Error('We can’t send email codes right now.'), { code: 'email_unavailable' }));
    renderWithProviders(<UnlockBrief {...props} />);
    await userEvent.click(screen.getByRole('button', { name: /download brief/i }));
    await userEvent.type(screen.getByLabelText(/where should we send/i), 'me@firm.in');
    await userEvent.click(screen.getByRole('button', { name: /send code/i }));
    expect(await screen.findByText(/can’t send email codes/i)).toBeInTheDocument();
    expect(screen.getAllByRole('link', { name: /continue with google/i }).length).toBeGreaterThan(0);
  });

  it('a signed-in visitor skips the email step', async () => {
    auth.isAuthenticated = true;
    renderWithProviders(<UnlockBrief {...props} />);
    await userEvent.click(screen.getByRole('button', { name: /download brief/i }));
    await waitFor(() => expect(api.downloadTenderBrief).toHaveBeenCalled());
    expect(auth.sendOtp).not.toHaveBeenCalled();
  });
});
