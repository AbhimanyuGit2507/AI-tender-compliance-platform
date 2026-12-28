import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { MemoryRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ToastProvider } from '../../ui';
import api from '../../services/api';
import { ChangesTab } from './ChangesTab';
import { ClauseText, PathToEligible, WhatIf } from './Decision';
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
  it('says that accepting a cancellation closes the tender', async () => {
    vi.spyOn(api, 'getCorrigenda').mockResolvedValue([{ ...change, field_key: null, field_label: null, needs_value: false, cancels_tender: true, original_text: '', updated_text: 'This NIT is hereby cancelled' }]);
    show(<ChangesTab t={{ id: 't1', unlocked: ['read'] }} />);
    expect(await screen.findByRole('button', { name: 'Mark as cancelled' })).toBeEnabled();
    expect(screen.queryByText('Not stated')).toBeNull();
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

describe('the AI reading of a clause', () => {
  const row = (id, extra) => ({
    requirement_id: id, title: id, status: 'NEEDS_REVIEW', kind: 'turnover', need: '₹3 Cr', have: '₹3.6 Cr', confirmable: true, routes: [],
    citation: { page: 4, snippet: 'Turnover of Rs. 3 Crore from road works.' }, unread: ['from road works'], reading: null, ...extra,
  });
  const path = [
    row('Plain'), row('Extra', { reading: { role: 'extra_condition', check: 'Check that the turnover is from road works.', proof: 'from road works', quick: false } }),
    row('Quick', { reading: { role: 'proof', check: 'Look for the certificate.', proof: 'x', quick: true } }), row('Short', { status: 'NON_COMPLIANT', confirmable: false }),
  ];
  const list = () => show(<PathToEligible tenderId="t1" path={path} routes={[]} sectionFor={() => ['/x', 'Update']} />);

  it('says it is an AI reading and leaves the answer to the user', () => {
    list();
    expect(screen.getAllByText(/AI reading\. It can be wrong/)).toHaveLength(2);
    expect(screen.getByText(/further condition.*Check that the turnover is from road works\./)).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'We meet this' })).toHaveLength(3);
  });
  it('keeps failures first and puts the quick ones together', () => {
    const { container } = list();
    expect([...container.querySelectorAll('.vd-path .row-between > .strong')].map((x) => x.textContent)).toEqual(['Short', 'Quick', 'Plain', 'Extra']);
  });
});
