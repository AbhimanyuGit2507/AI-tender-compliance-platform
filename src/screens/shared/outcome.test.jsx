import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import { OutcomeDialog } from './TenderBits';

it('does not drop a price it cannot read', async () => {
  const onSave = vi.fn();
  renderWithProviders(<OutcomeDialog tender={{ outcome: { our_quote_inr: 14200000 } }} stage="lost" editing onClose={() => {}} onSave={onSave} />);
  const ours = screen.getByLabelText('Your quoted price');
  expect(ours).toHaveValue('14200000');
  await userEvent.clear(ours);
  await userEvent.type(ours, '1.4 crs');
  await userEvent.click(screen.getByRole('button', { name: 'Save result' }));
  expect(await screen.findByText('Write an amount like ₹50 L or ₹2 Cr.')).toBeInTheDocument();
  expect(onSave).not.toHaveBeenCalled();
  await userEvent.clear(ours);
  await userEvent.type(ours, '1.4 cr');
  await userEvent.click(screen.getByRole('button', { name: 'Save result' }));
  await waitFor(() => expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ our_quote_inr: 14000000, winning_quote_inr: null })));
});
