import { screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { renderWithProviders } from '../test/render';
import { TopbarTitle } from './AppShell';

describe('top bar page title', () => {
  it('shows the page name as the h1 on a top-level page', () => {
    renderWithProviders(<header role="banner"><TopbarTitle /></header>, { route: '/find' });
    const h1 = within(screen.getByRole('banner')).getByRole('heading', { level: 1 });
    expect(h1).toHaveTextContent('Find tenders');
  });

  it.each([['/today', 'Today'], ['/tenders', 'My tenders'], ['/company', 'Company'], ['/instruments', 'EMD and guarantees'], ['/billing', 'Billing'], ['/settings', 'Settings']])(
    '%s -> %s', (route, title) => {
      renderWithProviders(<TopbarTitle />, { route });
      expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent(title);
    },
  );

  it('on a tender page shows a My tenders link, not a heading', () => {
    renderWithProviders(<TopbarTitle />, { route: '/tenders/123' });
    expect(screen.getByRole('link', { name: 'My tenders' })).toHaveAttribute('href', '/tenders');
    expect(screen.queryByRole('heading', { level: 1 })).toBeNull();
  });
});
