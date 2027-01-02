import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import Find from '../Find';

vi.mock('../../context/AuthContext', () => ({ useAuth: () => ({ user: { user_id: 'u1', tenant_id: 'co1' }, logout: vi.fn() }) }));
afterEach(() => vi.unstubAllGlobals());

const tender = (id) => ({ external_id: id, title: `Road ${id}`, estimated_value_inr: 1e6, qualification: { verdict: 'QUALIFIED', basis: '' } });

function serve(pages) {
  vi.stubGlobal('fetch', vi.fn(async (url) => {
    const u = new URL(String(url), 'http://x');
    const n = Number(u.searchParams.get('page') || 1);
    const body = u.pathname === '/api/discovery/feed'
      ? { total_count: 340, page: n, has_more: n < pages.length, qualified_count: pages[n - 1].length, profile_complete: true, feed: pages[n - 1] }
      : [];
    return new Response(JSON.stringify(body), { status: 200, headers: { 'content-type': 'application/json' } });
  }));
}

it('goes on to the next page when nothing on the first one is a fit', async () => {
  serve([[], [tender('T2')]]);
  renderWithProviders(<Find />, { route: '/find?fit=1' });
  await userEvent.click(await screen.findByRole('button', { name: 'Check more tenders' }));
  expect(await screen.findByText('Road T2')).toBeInTheDocument();
  expect(screen.queryByText(/No open tenders match/)).toBeNull();
});

it('shows a tender once when it slides onto the next page', async () => {
  serve([[tender('T1'), tender('T2')], [tender('T2'), tender('T3')]]);
  renderWithProviders(<Find />, { route: '/find' });
  await userEvent.click(await screen.findByRole('button', { name: 'Show more tenders' }));
  await screen.findByText('Road T3');
  expect(within(document.body).getAllByRole('article')).toHaveLength(3);
});

it('keeps what is being typed and the filter chosen meanwhile', async () => {
  serve([[tender('T1')]]);
  renderWithProviders(<Find />, { route: '/find' });
  const box = screen.getByRole('searchbox');
  await userEvent.type(box, 'road ');
  await userEvent.selectOptions(screen.getByLabelText('State'), 'goa');
  const asked = () => new URL(String(fetch.mock.calls.filter(([u]) => String(u).includes('/discovery/feed')).at(-1)[0]), 'http://x').searchParams;
  await waitFor(() => expect(asked().get('q')).toBe('road'));
  expect(asked().get('state')).toBe('goa');
  expect(box).toHaveValue('road ');
  await userEvent.type(box, 'work');
  await waitFor(() => expect(asked().get('q')).toBe('road work'));
  expect(box).toHaveValue('road work');
});
