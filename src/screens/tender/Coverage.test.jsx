import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { Coverage } from './OverviewTab';

describe('Coverage', () => {
  it('names the pages that were not read', () => {
    render(<Coverage c={{ pages_total: 120, pages_read: 118, pages_unreadable: [14, 15] }} />);
    expect(screen.getByText('We read 118 of 120 pages.')).toBeInTheDocument();
    expect(screen.getByText(/Check pages 14, 15 yourself/)).toBeInTheDocument();
  });
  it('stays silent for a full read and for older tenders with no record', () => {
    const { container, rerender } = render(<Coverage c={{ pages_total: 9, pages_read: 9 }} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<Coverage c={undefined} />);
    expect(container).toBeEmptyDOMElement();
  });
});
