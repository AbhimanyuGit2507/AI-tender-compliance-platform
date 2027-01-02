import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useState } from 'react';
import { describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../test/render';
import { AddTenderDialog } from './AppShell';

const upload = vi.hoisted(() => vi.fn());
vi.mock('../data/hooks', async () => {
  const { useMutation } = await import('@tanstack/react-query');
  return {
    useCredits: () => ({ data: { costs: { read: 15 }, dailyFreeAvailable: false } }),
    useTenders: () => ({ data: [] }),
    useUploadTender: () => useMutation({ mutationFn: (v) => upload(v) }),
  };
});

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

describe('adding files', () => {
  const pdf = (n) => new File(['%PDF'], `f${n}.pdf`, { type: 'application/pdf' });

  it('says how many were left out', async () => {
    renderWithProviders(<Host onClosed={() => {}} />);
    await userEvent.upload(document.querySelector('input[type="file"]'), Array.from({ length: 12 }, (_, n) => pdf(n)));
    expect(screen.getByText(/10 files fit in one upload, so 2 of them were left out/)).toBeInTheDocument();
    expect(screen.getAllByRole('listitem')).toHaveLength(10);
  });

  it('stops the upload on Cancel and says what may have arrived', async () => {
    let signal;
    upload.mockImplementation((v) => new Promise((_, no) => { signal = v.signal; signal.addEventListener('abort', () => no(new Error('stopped'))); }));
    renderWithProviders(<Host onClosed={() => {}} />);
    await userEvent.upload(document.querySelector('input[type="file"]'), pdf(1));
    await userEvent.click(screen.getByRole('button', { name: /read tender/i }));
    await userEvent.keyboard('{Escape}'); // a slip of the hand must not throw the upload away
    expect(screen.getByRole('button', { name: 'Cancel' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Cancel' }));
    expect(signal.aborted).toBe(true);
    expect(await screen.findByText(/Upload cancelled/)).toBeInTheDocument();
    expect(screen.queryByText('stopped')).toBeNull();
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
