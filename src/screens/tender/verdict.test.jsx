import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ToastProvider } from '../../ui';
import api from '../../services/api';
import { ChangesTab } from './ChangesTab';
import { ClauseText, WhatIf } from './Decision';
import { ConfirmList } from '../company/ConfirmList';

const show = (ui) => render(
  <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
    <MemoryRouter><ToastProvider>{ui}</ToastProvider></MemoryRouter>
  </QueryClientProvider>,
);
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const change = {
  id: 'c1', field_name: 'EMD', field_key: 'emd_inr', field_label: 'EMD', field_kind: 'money', old_display: '₹9 lakh', new_display: null,
  needs_value: true, updated_text: 'EMD is Rs. 1 lakh or Rs. 2 lakh', status: 'pending', impact_type: 'major', created_at: '2026-12-01T00:00:00',
};

describe('corrigendum changes', () => {
  it('asks for a value it could not read, then sends it in rupees', async () => {
    vi.spyOn(api, 'getCorrigenda').mockResolvedValue([change]);
    const apply = vi.spyOn(api, 'applyCorrigendum').mockResolvedValue({ applied: 1, verdict_before: 'ELIGIBLE', verdict_after: 'NOT_ELIGIBLE', bid_file_stale: true });
    show(<ChangesTab t={{ id: 't1', unlocked: ['read'] }} />);
    const accept = await screen.findByRole('button', { name: 'Accept' });
    expect(accept).toBeDisabled();
    await userEvent.type(screen.getByLabelText('EMD, new value'), '2 lakh');
    await userEvent.click(accept);
    expect(apply).toHaveBeenCalledWith('t1', { change_ids: ['c1'], values: { c1: 200000 } });
    expect(await screen.findByText(/the result changed.*Make your bid file again/)).toBeInTheDocument();
  });
});

describe('details to confirm', () => {
  it('sends the date the user adds and offers no one-tap yes before that', async () => {
    vi.spyOn(api, 'listPendingFacts').mockResolvedValue([{
      id: 'f1', type: 'work', label: 'Completed work', filename: 'cc.pdf', missing: ['completion_date'], required: ['name', 'client', 'value_inr'],
      fields: { name: 'Road at Karad', client: 'PWD', value_inr: 48500000, completion_date: null, completion_year: null },
    }]);
    const confirm = vi.spyOn(api, 'confirmPendingFact').mockResolvedValue({});
    show(<ConfirmList />);
    await userEvent.click(await screen.findByRole('button', { name: 'Fill in' }));
    expect(screen.queryByRole('button', { name: 'Correct' })).toBeNull();
    await userEvent.type(screen.getByLabelText('Date completed'), '2025-06-30');
    await userEvent.click(screen.getByRole('button', { name: 'Save and confirm' }));
    await waitFor(() => expect(confirm).toHaveBeenCalledWith('f1', { name: 'Road at Karad', client: 'PWD', value_inr: 48500000, completion_date: '2025-06-30' }));
  });
});

describe('what if', () => {
  it('sends only the numbers typed', async () => {
    const run = vi.spyOn(api, 'whatIfEligibility').mockResolvedValue({ verdict: 'ELIGIBLE', changed: [], notes: [], still_open: [] });
    show(<WhatIf tenderId="t1" />);
    await userEvent.click(screen.getByText('What if your numbers were different?'));
    await userEvent.type(screen.getByLabelText('Net worth'), '3 cr');
    await userEvent.click(screen.getByRole('button', { name: 'See the result' }));
    await waitFor(() => expect(run).toHaveBeenCalledWith('t1', { net_worth_inr: 30000000, works_count: 1 }));
    expect(await screen.findByText('Eligible')).toBeInTheDocument();
  });
});

describe('the clause to check', () => {
  it('marks the words we could not settle, whatever their spacing or symbols', () => {
    const { container } = show(<ClauseText snippet={'Valid ISO 9001 (2015) from an  accredited body.'} unread={['an accredited body', '(2015)', 'not in it']} />);
    expect([...container.querySelectorAll('mark')].map((m) => m.textContent)).toEqual(['(2015)', 'an  accredited body']);
    expect(container.querySelector('blockquote')).toHaveTextContent('Valid ISO 9001 (2015) from an accredited body.');
  });
  it('shows the plain clause when nothing in it can be marked', () => {
    const { container } = show(<ClauseText snippet="The bidder shall own a plant." unread={['a second amount in the clause']} />);
    expect(container.querySelector('mark')).toBeNull();
    expect(screen.getByText('The bidder shall own a plant.')).toBeInTheDocument();
  });
});
