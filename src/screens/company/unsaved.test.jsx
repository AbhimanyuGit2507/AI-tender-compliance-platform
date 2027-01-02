import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Link, Route, Routes } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import Details from './Details';

afterEach(() => vi.restoreAllMocks());

it('asks before a link leaves a form with unsaved changes', async () => {
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false);
  const vault = { company_name: 'Apna Infra' };
  renderWithProviders(
    <><Link to="/company/finances">Finances</Link>
      <Routes><Route path="/company/details" element={<Details vault={vault} />} /><Route path="*" element={<p>Left</p>} /></Routes></>,
    { route: '/company/details' },
  );
  await userEvent.type(screen.getByLabelText('Company name'), ' Pvt Ltd');
  await userEvent.click(screen.getByRole('link', { name: 'Finances' }));
  expect(confirm).toHaveBeenCalledOnce();
  expect(screen.getByLabelText('Company name')).toHaveValue('Apna Infra Pvt Ltd');
  confirm.mockReturnValue(true);
  await userEvent.click(screen.getByRole('link', { name: 'Finances' }));
  expect(await screen.findByText('Left')).toBeInTheDocument();
});

it('does not ask when nothing was changed', async () => {
  const confirm = vi.spyOn(window, 'confirm');
  renderWithProviders(
    <><Link to="/today">Today</Link><Routes><Route path="/company/details" element={<Details vault={{ company_name: 'A' }} />} /><Route path="*" element={<p>Left</p>} /></Routes></>,
    { route: '/company/details' },
  );
  await userEvent.click(screen.getByRole('link', { name: 'Today' }));
  expect(screen.getByText('Left')).toBeInTheDocument();
  expect(confirm).not.toHaveBeenCalled();
});
