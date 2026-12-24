import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import SignIn from './SignIn';

const api = vi.hoisted(() => ({
  register: vi.fn(),
  sendOtp: vi.fn(),
  verifyOtp: vi.fn(),
  loginWithGoogle: vi.fn(),
  forgotPassword: vi.fn(),
  login: vi.fn(),
  migrateGuestSession: vi.fn(),
  wakeServer: vi.fn(),
}));
vi.mock('../../services/api', () => ({ default: api }));
vi.mock('../../context/AuthContext', () => ({ useAuth: () => ({ refreshUser: vi.fn(), isAuthenticated: false }) }));
vi.mock('./PublicLayout', () => ({ default: ({ children }) => <main>{children}</main> }));

const emailDown = () => Object.assign(new Error('Email is down'), { status: 503, code: 'email_unavailable' });
const UNAVAILABLE = /we can.t send email codes right now\. continue with google or use your password\./i;

async function fillPasswordSignup() {
  await userEvent.click(screen.getByRole('button', { name: /use password instead/i }));
  await userEvent.type(screen.getByLabelText(/company name/i), 'Negi Builders');
  await userEvent.type(screen.getByLabelText(/^email$/i), 'a@b.in');
  await userEvent.type(screen.getByLabelText(/^password/i), 'Pw-123456');
}

describe('SignIn consent (PLAN-4 A4)', () => {
  beforeEach(() => Object.values(api).forEach((f) => f.mockReset()));

  it('shows separate alert and marketing consent with alerts pre-ticked', () => {
    renderWithProviders(<SignIn mode="signup" />, { route: '/signup' });
    expect(screen.getByLabelText(/tender alerts i set up/i)).toBeChecked();
    expect(screen.getByLabelText(/product updates and tips/i)).not.toBeChecked();
  });

  it('sends tender_alerts_opt_in true and marketing_opt_in false by default', async () => {
    api.register.mockRejectedValue(new Error('stop'));
    renderWithProviders(<SignIn mode="signup" />, { route: '/signup' });
    await fillPasswordSignup();
    await userEvent.click(screen.getByRole('button', { name: /create account/i }));
    expect(api.register).toHaveBeenCalledWith('Negi Builders', null, 'a@b.in', 'Pw-123456', null, false, true);
  });

  it('sends the choices the user made', async () => {
    api.register.mockRejectedValue(new Error('stop'));
    renderWithProviders(<SignIn mode="signup" />, { route: '/signup' });
    await fillPasswordSignup();
    await userEvent.click(screen.getByLabelText(/tender alerts i set up/i));
    await userEvent.click(screen.getByLabelText(/product updates and tips/i));
    await userEvent.click(screen.getByRole('button', { name: /create account/i }));
    expect(api.register).toHaveBeenCalledWith('Negi Builders', null, 'a@b.in', 'Pw-123456', null, true, false);
  });

  it('shows no consent lines on sign in', () => {
    renderWithProviders(<SignIn mode="login" />, { route: '/login' });
    expect(screen.queryByLabelText(/tender alerts i set up/i)).toBeNull();
  });
});

describe('SignIn welcome copy (PLAN-3 A4)', () => {
  it('says welcome credits arrive after email verification', () => {
    renderWithProviders(<SignIn mode="signup" />, { route: '/signup' });
    expect(screen.getByText(/25 welcome credits after you verify your email/i)).toBeInTheDocument();
  });
});

describe('SignIn when email is unavailable (PLAN-4 A5)', () => {
  beforeEach(() => Object.values(api).forEach((f) => f.mockReset()));

  it('OTP send 503 shows the Google/password alternative and highlights Google', async () => {
    api.sendOtp.mockRejectedValue(emailDown());
    renderWithProviders(<SignIn mode="login" />, { route: '/login' });
    const google = screen.getByRole('button', { name: /^continue with google$/i });
    expect(google).not.toHaveClass('btn-primary');
    await userEvent.type(screen.getByLabelText(/^email$/i), 'a@b.in');
    await userEvent.click(screen.getByRole('button', { name: /send code/i }));
    expect(await screen.findByText(UNAVAILABLE)).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: /^continue with google$/i })[0]).toHaveClass('btn-primary');
    expect(screen.getByRole('button', { name: /use your password/i })).toBeInTheDocument();
  });

  it('forgot-password 503 shows the same alternative', async () => {
    api.forgotPassword.mockRejectedValue(emailDown());
    renderWithProviders(<SignIn mode="login" />, { route: '/login' });
    await userEvent.click(screen.getByRole('button', { name: /use password instead/i }));
    await userEvent.click(screen.getByRole('button', { name: /forgot password/i }));
    await userEvent.type(screen.getByLabelText(/^email$/i), 'a@b.in');
    await userEvent.click(screen.getByRole('button', { name: /send reset code/i }));
    expect(await screen.findByText(UNAVAILABLE)).toBeInTheDocument();
  });
});
