import { QueryClient } from '@tanstack/react-query';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it, vi } from 'vitest';
import { renderWithProviders } from '../test/render';
import { api } from '../services/api';
import { useUpdateVault } from './hooks';

function Save() {
  const save = useUpdateVault();
  return <button type="button" onClick={() => save.mutate({ company_name: 'New name' })}>save</button>;
}

it('a new company name is loaded again where it is shown', async () => {
  vi.spyOn(api, 'updateCompanyVault').mockResolvedValue({});
  const qc = new QueryClient();
  ['workspaces', 'desk', 'alert-ideas'].forEach((k) => qc.setQueryData([k], 'old'));
  renderWithProviders(<Save />, { queryClient: qc });
  await userEvent.click(screen.getByText('save'));
  await waitFor(() => expect(['workspaces', 'desk', 'alert-ideas'].every((k) => qc.getQueryState([k]).isInvalidated)).toBe(true));
});
