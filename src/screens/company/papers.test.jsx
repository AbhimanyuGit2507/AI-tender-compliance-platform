import { fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import { ConfirmList } from './ConfirmList';
import { fromCompany } from './Letterhead';
import { PapersDrop } from './PapersDrop';
import { gstinAddsUp, followServer } from './shared';

const state = { docs: [], facts: [] };
const send = vi.fn();
const confirmMany = vi.fn();
vi.mock('../../data/hooks', () => ({ useCompanyDocuments: () => ({ data: state.docs }) }));
vi.mock('../../data/company', () => ({ useUploadCompanyDoc: () => ({ mutateAsync: send }), useLetterhead: () => ({}), useSaveLetterhead: () => ({}), useUploadLetterheadImage: () => ({}) }));
vi.mock('../../data/verdict', () => ({
  useCompanyChanged: () => () => {},
  usePendingFacts: () => ({ data: state.facts }),
  useConfirmFact: () => ({ mutate: () => {} }),
  useRejectFact: () => ({ mutate: () => {} }),
  useConfirmFacts: () => ({ mutate: confirmMany }),
}));

const file = (name, type = 'application/pdf') => new File([name], name, { type });
const drop = (files) => fireEvent.change(document.querySelector('input[type=file]'), { target: { files } });
const fact = (id, sure, more = {}) => ({ id, sure, type: 'registration', key: 'gstin', label: `Fact ${id}`, fields: { number: '1' }, required: ['number'], missing: [], ...more });

beforeEach(() => {
  state.docs = [];
  state.facts = [];
  send.mockReset();
  confirmMany.mockReset();
});

describe('company papers in one go', () => {
  it('sends every paper, two at a time, and leaves out files it cannot read', async () => {
    let now = 0;
    let most = 0;
    send.mockImplementation(async ({ file: f }) => {
      now += 1;
      most = Math.max(most, now);
      await new Promise((r) => { setTimeout(r, 5); });
      now -= 1;
      return { id: f.name, analysis_status: 'analyzed' };
    });
    renderWithProviders(<PapersDrop />);
    drop([...Array.from({ length: 7 }, (_, i) => file(`p${i}.pdf`)), file('setup.exe')]);
    await waitFor(() => expect(send).toHaveBeenCalledTimes(7));
    await waitFor(() => expect(now).toBe(0));
    expect(most).toBe(2);
    expect(send.mock.calls[0][0]).toMatchObject({ docType: 'auto', later: true });
    expect(screen.getByText(/use pdf, word, jpg or png/i)).toBeInTheDocument();
  });

  it('goes on after one file fails, and stops at the daily limit', async () => {
    send.mockImplementation(async ({ file: f }) => {
      if (f.name === 'bad.pdf') throw Object.assign(new Error('Server busy'), { status: 503 });
      if (f.name === 'c.pdf') throw Object.assign(new Error('Daily limit reached'), { status: 429 });
      return { id: f.name, analysis_status: 'analyzed' };
    });
    renderWithProviders(<PapersDrop />);
    drop(['bad.pdf', 'a.pdf', 'b.pdf', 'c.pdf', 'd.pdf', 'e.pdf', 'f.pdf'].map((n) => file(n)));
    expect(await screen.findByText('Daily limit reached')).toBeInTheDocument();
    expect(screen.getByText('Server busy')).toBeInTheDocument();
    expect(screen.queryByText('Next')).toBeNull();
    expect(send.mock.calls.length).toBeLessThan(7);
  });

  it('shows papers still being read after coming back to the page', () => {
    state.docs = [{ id: '1', filename: 'scan.pdf', analysis_status: 'processing' }, { id: '2', filename: 'done.pdf', analysis_status: 'analyzed' }];
    renderWithProviders(<PapersDrop />);
    expect(screen.getByText('scan.pdf')).toBeInTheDocument();
    expect(screen.queryByText('done.pdf')).toBeNull();
  });
});

describe('confirming what was read', () => {
  it('one button confirms only the sure ones', async () => {
    state.facts = [fact('a', true), fact('b', true), fact('c', false)];
    renderWithProviders(<ConfirmList />);
    await userEvent.click(screen.getByRole('button', { name: 'The 2 complete ones are correct' }));
    expect(confirmMany.mock.calls[0][0]).toEqual(['a', 'b']);
  });

  it('has no such button for a single detail', () => {
    state.facts = [fact('a', true), fact('c', false)];
    renderWithProviders(<ConfirmList />);
    expect(screen.queryByRole('button', { name: /are correct/ })).toBeNull();
  });
});

it('a refetch fills untouched fields and keeps what was typed', () => {
  const base = { gstin: '', address: 'Old' };
  expect(followServer({ gstin: '', address: 'Typed' }, base, { gstin: '27X', address: 'Old' })).toEqual({ gstin: '27X', address: 'Typed' });
});

it('a letterhead can be filled from what the company page knows', () => {
  expect(fromCompany({ company_name: 'Asha', location: 'Pen', gstin: '27X', office_email: 'a@b.in' }))
    .toEqual({ header_text: 'Asha', header_subtext: 'Pen', footer_text: 'GSTIN 27X · a@b.in' });
  expect(fromCompany({}).header_text).toBe('');
});

it('a mistyped GSTIN shows from its last character', () => {
  expect(gstinAddsUp('27AAKFA4321M1ZD')).toBe(true);
  expect(gstinAddsUp('27AAKFA4327M1ZD')).toBe(false);
});
