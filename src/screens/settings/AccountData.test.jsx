import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ToastProvider } from '../../ui';
import api from '../../services/api';
import { AccountData } from './AccountData';

const logout = vi.fn();
vi.mock('../../context/AuthContext', () => ({ useAuth: () => ({ logout }) }));

const COMPANY = { name: 'Asha Infra', credits: 40, tenders: 3, papers: 1, other_people: 2, pass_until: '2027-06-01T00:00:00' };
const about = (over) => ({ email: 'a@example.in', has_password: true, companies: [COMPANY], other_companies: 0, blocked: null, ...over });

const open = async (data) => {
  vi.spyOn(api, 'accountClosing').mockResolvedValue(data);
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter><ToastProvider><AccountData /></ToastProvider></MemoryRouter>
    </QueryClientProvider>,
  );
  fireEvent.click(screen.getByRole('button', { name: 'Delete my account' }));
};

beforeEach(() => { vi.restoreAllMocks(); logout.mockClear(); });

describe('deleting the account', () => {
  it('says what is lost and deletes only after the tick and the password', async () => {
    const close = vi.spyOn(api, 'closeAccount').mockResolvedValue({ closed: true });
    await open(about());
    expect(await screen.findByText('3 tenders and 1 paper are deleted')).toBeTruthy();
    expect(screen.getByText('40 credits unused, lost without a refund')).toBeTruthy();
    expect(screen.getByText('Other people who lose this company: 2')).toBeTruthy();
    expect(screen.getByText(/Annual pass until/)).toBeTruthy();
    const button = screen.getByRole('button', { name: 'Delete everything' });
    fireEvent.change(screen.getByLabelText('Your password'), { target: { value: 'secret' } });
    expect(button.disabled).toBe(true);
    fireEvent.click(screen.getByRole('checkbox'));
    expect(button.disabled).toBe(false);
    fireEvent.click(button);
    await waitFor(() => expect(logout).toHaveBeenCalled());
    expect(close).toHaveBeenCalledWith({ password: 'secret' });
  });

  it('keeps the account when the password is wrong', async () => {
    vi.spyOn(api, 'closeAccount').mockRejectedValue(Object.assign(new Error('That password is not right.'), { status: 400 }));
    await open(about());
    fireEvent.change(await screen.findByLabelText('Your password'), { target: { value: 'x' } });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: 'Delete everything' }));
    expect(await screen.findByText('That password is not right.')).toBeTruthy();
    expect(logout).not.toHaveBeenCalled();
  });

  it('uses a code by email for someone without a password', async () => {
    vi.spyOn(api, 'sendCloseCode').mockResolvedValue({ email: 'a@example.in' });
    const close = vi.spyOn(api, 'closeAccount').mockResolvedValue({ closed: true });
    await open(about({ has_password: false }));
    fireEvent.click(await screen.findByRole('button', { name: 'Send code' }));
    fireEvent.change(await screen.findByLabelText('Code'), { target: { value: '12 34 56' } });
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: 'Delete everything' }));
    await waitFor(() => expect(close).toHaveBeenCalledWith({ otp: '123456' }));
  });

  it('offers no button when support has to do it', async () => {
    await open(about({ blocked: { code: 'company_suspended', message: 'Write to support.' } }));
    expect(await screen.findByText('Write to support.')).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Delete everything' })).toBeNull();
  });
});
