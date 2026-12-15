import { readFileSync } from 'node:fs';
import { screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import PublicLayout from './PublicLayout';

vi.mock('../../context/AuthContext', () => ({ useAuth: () => ({ isAuthenticated: false }) }));
vi.mock('../../app/AppShell', () => ({ Logo: () => <span>logo</span> }));

describe('public pages are always light', () => {
  afterEach(() => document.documentElement.removeAttribute('data-theme'));

  it('pins data-theme=light on the wrapper even when the app theme is dark', () => {
    document.documentElement.setAttribute('data-theme', 'dark');
    const { container } = renderWithProviders(<PublicLayout><p>hi</p></PublicLayout>);
    expect(container.querySelector('.pub')).toHaveAttribute('data-theme', 'light');
    expect(screen.getByText('hi')).toBeInTheDocument();
  });

  it('tokens.css defines the light palette for [data-theme="light"] scopes, aliases included', () => {
    const css = readFileSync('src/ui/tokens.css', 'utf8');
    expect(css).toMatch(/:root,\s*\[data-theme='light'\]\s*\{\s*--ink:/);
    expect(css).toMatch(/\[data-theme='light'\],\s*\[data-theme='dark'\]\s*\{\s*--text-primary/);
  });
});
