import { Route, Routes } from 'react-router-dom';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import { ShellCtx } from '../../app/shellContext';
import api from '../../services/api';
import TenderPage from './TenderPage';

const mr = { code: 'mr', name: 'Marathi', native: 'मराठी' };
const language = { support: false, read_as: null, detected: mr, ask: null, declined: false, given_back: 0, reread: false, can_switch: true, extra_percent: 20 };
const open = (tender) => {
  vi.spyOn(api, 'getTender').mockResolvedValue({ id: 't1', title: 'Road', unlocked_stages: [], documents: [{ id: 'd', filename: 'a.pdf', status: 'error' }], ...tender });
  return renderWithProviders(
    <ShellCtx.Provider value={{ openAddTender: vi.fn() }}><Routes><Route path="/tenders/:id/:tab" element={<TenderPage />} /></Routes></ShellCtx.Provider>,
    { route: '/tenders/t1/overview' },
  );
};

let again;
beforeEach(() => {
  vi.spyOn(api, 'getCredits').mockResolvedValue({ balance: 50, costs: { read: 15 }, daily_free_available: false, language_costs: { language: 3 } });
  again = vi.spyOn(api, 'readTenderAgain').mockResolvedValue({});
});
afterEach(() => vi.restoreAllMocks());

it('offers the language when a notice made no sense without it', async () => {
  open({ status: 'invalid_document', summary: { is_invalid_doc: true, reason: 'Not a tender' }, language: { ...language, declined: true } });
  await userEvent.click(await screen.findByRole('button', { name: /Read in Marathi.*18 credits/ }));
  expect(again).toHaveBeenCalledWith('t1', 'mr');
  expect(screen.queryByText(/Not a tender/)).toBeNull();
});

it('names the whole price of reading again with language support', async () => {
  open({ status: 'error', summary: {}, language: { ...language, support: true, read_as: mr } });
  await userEvent.click(await screen.findByRole('button', { name: /Read again.*18 credits/ }));
  expect(again).toHaveBeenCalledWith('t1', undefined);
});

it('costs what it did for an ordinary tender', async () => {
  open({ status: 'error', summary: {} });
  expect(await screen.findByRole('button', { name: /Read again.*15 credits/ })).toBeInTheDocument();
});
