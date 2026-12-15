import { screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { renderWithProviders } from './render';

it('renders inside providers', () => {
  renderWithProviders(<p>hello</p>);
  expect(screen.getByText('hello')).toBeInTheDocument();
});
