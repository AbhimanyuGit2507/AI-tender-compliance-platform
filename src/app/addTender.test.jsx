import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../test/render';
import { AddTenderDialog } from './AppShell';

vi.mock('../data/hooks', () => ({
  useCredits: () => ({ data: { costs: { read: 15 }, dailyFreeAvailable: false } }),
  useTenders: () => ({ data: [] }),
  useUploadTender: () => ({ reset: () => {}, mutateAsync: vi.fn(), isPending: false }),
}));

function Host({ onClosed }) {
  const [open, setOpen] = useState(true);
  return <AddTenderDialog open={open} onClose={() => { setOpen(false); onClosed(); }} />;
}

describe('AddTenderDialog', () => {
  it('typing a name with spaces keeps focus and does not close the dialog', async () => {
    const onClosed = vi.fn();
    const { container } = renderWithProviders(<Host onClosed={onClosed} />);
    const fileInput = document.body.querySelector('input[type="file"]') || container.querySelector('input[type="file"]');
    await userEvent.upload(fileInput, new File(['%PDF'], 'nit.pdf', { type: 'application/pdf' }));
    const name = screen.getByLabelText(/tender name/i);
    await userEvent.clear(name);
    await userEvent.type(name, 'Road work phase two');
    expect(name).toHaveFocus();
    expect(name).toHaveValue('Road work phase two');
    expect(onClosed).not.toHaveBeenCalled();
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });
});

describe('language of the notice', () => {
  it('is found by itself unless one is chosen, and shows the price of a choice', async () => {
    renderWithProviders(<Host onClosed={() => {}} />);
    const list = screen.getByLabelText(/language of the notice/i);
    expect(list).toHaveValue('auto');
    expect(screen.getByText(/uses 15 credits/i)).toBeInTheDocument();
    await userEvent.selectOptions(list, 'gu');
    expect(screen.getByText(/support for gujarati adds 3 credits now/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /read tender.*18 credits/i })).toBeInTheDocument();
  });
});

describe('NotEnoughCreditsDialog', () => {
  it('sends the user to billing with the tender path and the blocked action', async () => {
    const { NotEnoughCreditsDialog } = await import('./AppShell');
    const { Routes, Route, useLocation } = await import('react-router-dom');
    function Where() { const l = useLocation(); return <p data-testid="where">{l.pathname + l.search}</p>; }
    renderWithProviders(
      <Routes>
        <Route path="/tenders/:id/:tab" element={<NotEnoughCreditsDialog need={{ required: 25, available: 10, stage: 'stage2_eligibility' }} onClose={() => {}} />} />
        <Route path="/billing" element={<Where />} />
      </Routes>,
      { route: '/tenders/t1/eligibility' },
    );
    await userEvent.click(screen.getByRole('button', { name: /buy credits/i }));
    expect(screen.getByTestId('where')).toHaveTextContent('/billing?next=%2Ftenders%2Ft1%2Feligibility&action=eligibility');
  });
});
