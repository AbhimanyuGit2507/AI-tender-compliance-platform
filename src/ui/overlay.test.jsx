import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../test/render';
import { Dialog } from './index';

function Harness({ onClose }) {
  const [v, setV] = useState('');
  return (
    // A fresh onClose identity every render, like an inline arrow in a parent.
    <Dialog open title="Add tender" onClose={() => onClose()}>
      <input aria-label="Tender name" value={v} onChange={(e) => setV(e.target.value)} />
    </Dialog>
  );
}

describe('useOverlay focus trap', () => {
  it('keeps focus in the input while typing when onClose identity changes', async () => {
    const onClose = vi.fn();
    renderWithProviders(<Harness onClose={onClose} />);
    const input = screen.getByLabelText('Tender name');
    await userEvent.click(input);
    await userEvent.type(input, 'Road work');
    expect(input).toHaveFocus();
    expect(input).toHaveValue('Road work');
    expect(onClose).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });

  it('still closes on Escape', async () => {
    const onClose = vi.fn();
    renderWithProviders(<Harness onClose={onClose} />);
    await userEvent.keyboard('{Escape}');
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
