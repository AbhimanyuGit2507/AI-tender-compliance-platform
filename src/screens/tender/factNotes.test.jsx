import { screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import { OverviewTab } from './OverviewTab';

vi.mock('../../data/phase2', () => ({ useInstruments: () => ({ data: [] }) }));

const show = (summary) =>
  renderWithProviders(<OverviewTab t={{ id: '1', emd: null, value: 100, summary }} />);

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
  it('says "Nil" when the notice asks for no EMD, not "not found"', () => {
    renderWithProviders(<OverviewTab t={{ id: '1', emd: 0, value: 100, summary: {}, documents: [{ status: 'done' }] }} />);
    expect(screen.getByText('Nil')).toBeInTheDocument();
    expect(screen.getByText(/Tender fee, /).textContent).not.toMatch(/EMD/);
  });
});
