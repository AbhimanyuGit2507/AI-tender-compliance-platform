import { Route, Routes } from 'react-router-dom';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import { ShellCtx } from '../../app/shellContext';
import { ApiError } from '../../services/api';
import api from '../../services/api';
import { useAuth } from '../../context/AuthContext';
import TenderPage from './TenderPage';
import { PackItem } from './bidfile/PackItem';

vi.mock('../../context/AuthContext', async (load) => ({ ...(await load()), useAuth: vi.fn() }));

const nit = { id: 'nit', filename: 'NIT.pdf', category: 'nit', status: 'done', page_count: 9 };
const corr = { id: 'corr', filename: 'Corrigendum.pdf', category: 'corrigendum', is_corrigendum: true, status: 'done', page_count: 2 };
const change = { id: 'c1', field_name: 'EMD', updated_text: 'EMD shall be Rs. 2 lakh', page_number: 1, citation_status: 'verified', status: 'pending', corrigendum_doc_id: 'corr', impact_type: 'minor' };
let tender;
const open = (tab, over = {}) => {
  tender = { id: 't1', title: 'Road', status: 'ready', unlocked_stages: ['read'], summary: {}, requirements_count: 3, page_count: 9, documents: [nit], ...over };
  vi.spyOn(api, 'getTender').mockImplementation(async () => tender);
  return renderWithProviders(
    <ShellCtx.Provider value={{ openAddTender: vi.fn() }}><Routes><Route path="/tenders/:id/:tab" element={<TenderPage />} /></Routes></ShellCtx.Provider>,
    { route: `/tenders/t1/${tab}` },
  );
};

beforeEach(() => {
  useAuth.mockReturnValue({ user: { workspace_role: 'owner' } });
  vi.spyOn(api, 'getCredits').mockResolvedValue({ balance: 50, costs: { read: 15, eligibility: 25 }, daily_free_available: false });
  vi.spyOn(api, 'request').mockResolvedValue(null);
  vi.spyOn(api, 'getCorrigenda').mockResolvedValue([]);
  vi.spyOn(api, 'getBOQ').mockResolvedValue(null);
});
afterEach(() => vi.restoreAllMocks());

it('says why a corrigendum shows no changes', async () => {
  open('changes', { documents: [nit, { ...corr, processing_error: 'Changes could not be detected (AI service unavailable).' }] });
  expect(await screen.findByText(/Changes could not be detected/)).toBeInTheDocument();
});

it('says why there are no BOQ lines', async () => {
  open('boq', { documents: [nit, { id: 'b', filename: 'BOQ.xlsx', category: 'boq', status: 'error', processing_error: 'Unsupported file format.' }] });
  expect(await screen.findByText(/Unsupported file format/)).toBeInTheDocument();
});

it('shows the changes as soon as the corrigendum has been read', async () => {
  open('changes', { documents: [nit, { ...corr, status: 'processing' }] });
  expect(await screen.findByText('No changes yet')).toBeInTheDocument();
  api.getCorrigenda.mockResolvedValue([change]);
  tender = { ...tender, documents: [nit, corr] };
  expect(await screen.findByText('EMD', {}, { timeout: 5000 })).toBeInTheDocument();
}, 8000);

it('opens the page of the file that is quoted', async () => {
  const image = vi.spyOn(api, 'fetchPageImage').mockResolvedValue('blob:x');
  URL.revokeObjectURL ||= vi.fn();
  api.getCorrigenda.mockResolvedValue([change]);
  open('changes', { documents: [nit, corr] });
  await userEvent.click(await screen.findByRole('button', { name: /p\. 1/ }));
  await userEvent.click(screen.getByRole('button', { name: 'Open page 1' }));
  await waitFor(() => expect(image).toHaveBeenCalledWith('t1', 1, expect.objectContaining({ docId: 'corr' })));
  expect(screen.getByText('Page 1 of 2')).toBeInTheDocument();
});

const askToDelete = async () => {
  await userEvent.click(await screen.findByRole('button', { name: 'More actions' }));
  await userEvent.click(await screen.findByText('Delete tender'));
};

it('says that an unread tender gives its credits back, and a read one does not', async () => {
  const page = open('overview', { status: 'processing', documents: [{ ...nit, status: 'queued' }] });
  await askToDelete();
  expect(screen.getByText(/It has not been read yet, so its credits or free read come back/)).toBeInTheDocument();
  page.unmount();
  open('changes');
  await askToDelete();
  expect(screen.getByText(/Credits already used are not returned/)).toBeInTheDocument();
});

it('offers another file instead of a paid check when the tender states no condition', async () => {
  open('eligibility', { requirements_count: 0 });
  expect(await screen.findByText('No eligibility clauses found')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /Add another file/ })).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /Check eligibility/ })).toBeNull();
  expect(screen.getByText('Nothing to check yet')).toBeInTheDocument();
});

it('keeps the reason on the page when the server refuses a check', async () => {
  vi.spyOn(api, 'runComplianceCheck').mockRejectedValue(new ApiError(409, 'tender_not_ready', 'This tender has not been read yet.'));
  open('eligibility');
  const buttons = await screen.findAllByRole('button', { name: /Check eligibility/ });
  await userEvent.click(buttons.at(-1));
  expect(await screen.findByText('This tender has not been read yet.')).toBeInTheDocument();
});

it('gets the files again when the portal had no notice', async () => {
  const again = vi.spyOn(api, 'importDiscoveryTender').mockResolvedValue({ tender_id: 't1', status: 'processing' });
  open('overview', { status: 'error', unlocked_stages: [], requirements_count: 0, summary: { itr_irn: 'T9', error: 'The portal did not give us the tender notice.' }, documents: [{ ...nit, id: 'b', category: 'boq' }] });
  await userEvent.click(await screen.findByRole('button', { name: /Get the files again/ }));
  expect(again).toHaveBeenCalledWith('T9');
  expect(screen.queryByRole('button', { name: /Read again/ })).toBeNull();
});

it.each([['owner', 1], ['member', 0]])('%s: %i button to remove an uploaded paper', async (role, buttons) => {
  useAuth.mockReturnValue({ user: { workspace_role: role } });
  const item = { id: 'pan', kind: 'paper', title: 'PAN card', state: 'ready', has_document: true, needs: [], attachments: [], fields: [], blank_count: 0, files: [{ id: 'f', filename: 'pan.pdf' }] };
  renderWithProviders(<ul><PackItem tenderId="t1" item={item} onPreview={vi.fn()} /></ul>);
  await userEvent.click(screen.getByRole('button', { name: /PAN card/ }));
  expect(screen.queryAllByRole('button', { name: 'Remove pan.pdf' })).toHaveLength(buttons);
});
