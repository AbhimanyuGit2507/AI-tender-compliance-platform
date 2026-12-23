import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { OverviewTab } from './OverviewTab';

vi.mock('../../data/phase2', () => ({ useInstruments: () => ({ data: [] }) }));
vi.mock('../../ui', async (load) => ({ ...(await load()), useToast: () => ({ toast: () => {} }) }));

const show = (summary) =>
  render(<MemoryRouter><OverviewTab t={{ id: '1', emd: null, value: 100, summary }} /></MemoryRouter>);

describe('fact notes', () => {
  const fact_notes = { emd: 'The notice gives several amounts for EMD: ₹50,000, ₹90,000.' };
  it('says what to check instead of "not found"', () => {
    show({ fact_notes });
    expect(screen.getByText(fact_notes.emd)).toBeInTheDocument();
    expect(screen.getByText(/Check the notice/)).toBeInTheDocument();
  });
  it('is dropped once an accepted corrigendum settles the value', () => {
    show({ fact_notes, corrigendum_values: { emd_inr: {} } });
    expect(screen.queryByText(fact_notes.emd)).toBeNull();
  });
});
