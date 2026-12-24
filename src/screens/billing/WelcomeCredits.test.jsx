import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import api from '../../services/api';
import { WelcomeCredits } from './WelcomeCredits';

const credits = vi.hoisted(() => ({ data: { welcomeWaiting: 25 } }));
vi.mock('../../data/hooks', () => ({ useCredits: () => credits, invalidateBilling: vi.fn() }));

beforeEach(() => { vi.restoreAllMocks(); credits.data = { welcomeWaiting: 25 }; });

it('sends a code, keeps the dialog on a wrong one and adds the credits on the right one', async () => {
  vi.spyOn(api, 'sendConfirmCode').mockResolvedValue({ email: 'a@b.in' });
  const confirm = vi.spyOn(api, 'confirmEmail').mockRejectedValueOnce(new Error('Incorrect code')).mockResolvedValue({ credits_added: 25 });
  renderWithProviders(<WelcomeCredits />, { route: '/billing' });
  expect(screen.getByText(/25 free credits are waiting/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole('button', { name: 'Send code' }));
  expect(await screen.findByText(/a@b\.in/)).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText('Code'), '12 34x56');
  await userEvent.click(screen.getByRole('button', { name: 'Confirm email' }));
  expect(await screen.findByText('Incorrect code')).toBeInTheDocument();
  await userEvent.clear(screen.getByLabelText('Code'));
  await userEvent.type(screen.getByLabelText('Code'), '654321{Enter}');
  expect(await screen.findByText('Email confirmed. 25 credits added.')).toBeInTheDocument();
  expect(confirm.mock.calls).toEqual([['123456'], ['654321']]);
});

it('says why a code could not be sent, and shows nothing when no credits wait', async () => {
  vi.spyOn(api, 'sendConfirmCode').mockRejectedValue(new Error('Please wait 20 seconds'));
  const { unmount } = renderWithProviders(<WelcomeCredits />, { route: '/billing' });
  await userEvent.click(screen.getByRole('button', { name: 'Send code' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('Please wait 20 seconds');
  unmount();
  credits.data = { welcomeWaiting: 0 };
  renderWithProviders(<WelcomeCredits />, { route: '/billing' });
  expect(screen.queryByRole('button', { name: 'Send code' })).toBeNull();
});
