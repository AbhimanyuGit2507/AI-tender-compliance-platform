import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import { nextAction, toTender } from '../../data/tender';
import { stageState } from '../../lib/costState';
import { LanguageDialog, LanguageLine, LanguageQuestion } from './TenderLanguage';

const mutate = vi.fn();
vi.mock('../../data/hooks', () => ({
  useCredits: () => ({ data: { balance: 40, languageCosts: { language: 3, read: 18, eligibility: 30, bid_file: 72 } } }),
  useTenderLanguage: () => ({ mutate, isPending: false }),
}));

const gu = { code: 'gu', name: 'Gujarati', native: 'ગુજરાતી' };
const hi = { code: 'hi', name: 'Hindi', native: 'हिन्दी' };
const tender = (language, status = 'needs_language') => toTender({
  id: 't1', status, unlocked_stages: ['read'], costs: { read: 18, eligibility: 30, bid_file: 72 },
  language: { support: false, read_as: null, detected: gu, ask: null, declined: false, given_back: 0, reread: false, can_switch: true, extra_percent: 20, ...language },
});

describe('a notice in another language', () => {
  beforeEach(() => mutate.mockReset());

  it('names the language and the whole price before anything is charged', async () => {
    renderWithProviders(<LanguageQuestion t={tender({ ask: { kind: 'add', detected: gu, chosen: null, credits: 3 } })} />);
    expect(screen.getByRole('heading', { name: /in Gujarati \(ગુજરાતી\)/ })).toBeInTheDocument();
    expect(screen.getByText(/3 credits now, and 20% more.*30 credits.*72/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /read in gujarati/i }));
    expect(mutate.mock.calls[0][0]).toEqual({ action: 'add', language: 'gu' });
  });

  it('lets the user go on without it', async () => {
    renderWithProviders(<LanguageQuestion t={tender({ ask: { kind: 'add', detected: gu, chosen: null, credits: 3 } })} />);
    await userEvent.click(screen.getByRole('button', { name: /continue without it/i }));
    expect(mutate.mock.calls[0][0]).toEqual({ action: 'decline', language: undefined });
  });

  it('asks to switch when another language was chosen, at no cost', async () => {
    renderWithProviders(<LanguageQuestion t={tender({ support: true, read_as: hi, ask: { kind: 'switch', detected: gu, chosen: hi, credits: 0 } })} />);
    expect(screen.getByRole('heading', { name: /looks like Gujarati, not Hindi/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /keep hindi/i })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: /switch to gujarati/i }));
    expect(mutate.mock.calls[0][0]).toEqual({ action: 'switch', language: 'gu' });
  });

  it('says when the extra came back or the notice was read without support', () => {
    const { unmount } = renderWithProviders(<LanguageLine t={tender({ detected: { code: 'en', name: 'English' }, given_back: 3 }, 'ready')} />);
    expect(screen.getByText(/is in English.*3 credits.*came back/)).toBeInTheDocument();
    unmount();
    renderWithProviders(<LanguageLine t={tender({ declined: true }, 'ready')} />);
    expect(screen.getByText(/read without language support/)).toBeInTheDocument();
  });

  it('can be read in a chosen language later', async () => {
    renderWithProviders(<LanguageDialog t={toTender({ id: 't2', status: 'ready' })} open onClose={() => {}} />);
    const go = screen.getByRole('button', { name: /read again/i });
    expect(go).toBeDisabled();
    await userEvent.selectOptions(screen.getByLabelText(/written in/i), 'mr');
    await userEvent.click(go);
    expect(mutate.mock.calls[0][0]).toEqual({ action: 'add', language: 'mr' });
  });

  it('is neither read nor failed while it waits', () => {
    const t = tender({ ask: { kind: 'add', detected: gu, chosen: null, credits: 3 } });
    expect([t.processing, t.failed, t.needsLanguage]).toEqual([false, false, true]);
    expect(nextAction(t).key).toBe('language');
    expect(stageState('read', { ...t, unlocked: [] }).text).toBe('Waiting for you');
  });

  it('says that a tender brought in from the free read is not read yet', () => {
    const t = toTender({ id: 't4', status: 'trial', documents: [{ status: 'queued' }] });
    expect([t.processing, t.failed, t.unlocked]).toEqual([false, false, []]);
    expect(nextAction(t)).toMatchObject({ key: 'read', costKey: 'read' });
    expect(stageState('read', t).text).toBe('Not read yet');
  });

  it('shows nothing on an ordinary tender', () => {
    const t = toTender({ id: 't3', status: 'ready' });
    expect([t.language, t.costs, t.needsLanguage]).toEqual([null, null, false]);
    expect(renderWithProviders(<LanguageLine t={t} />).queryByText(/language/i)).toBeNull();
  });
});
