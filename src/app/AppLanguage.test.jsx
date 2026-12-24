import { Suspense } from 'react';
import { act, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../test/render';
import { loadTexts, setAppLanguage } from '../lib/i18n';
import { AppLanguage } from './AppLanguage';
import { AppLanguagePanel } from '../screens/Settings';

afterEach(() => { act(() => setAppLanguage('en')); vi.restoreAllMocks(); });

it('keeps the focus on the language list when every screen is drawn anew', async () => {
  await loadTexts('hi');
  await act(async () => {
    renderWithProviders(<Suspense fallback={null}><AppLanguage><AppLanguagePanel /></AppLanguage></Suspense>, { route: '/settings' });
  });
  await act(async () => { await userEvent.selectOptions(screen.getByRole('combobox'), 'hi'); });
  expect(await screen.findByText('ऐप की भाषा')).toBeInTheDocument();
  expect(screen.getByRole('combobox')).toHaveFocus();
  expect(screen.queryByRole('button', { name: 'Reload' })).toBeNull();
});
