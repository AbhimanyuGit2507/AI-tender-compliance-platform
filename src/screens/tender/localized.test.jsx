import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import { useTr } from '../../data/localized';
import { Localized } from './Localized';

const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
let reply;
let calls;
beforeEach(() => {
  localStorage.clear();
  calls = [];
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => { calls.push([url, init.body && JSON.parse(init.body)]); return reply(); }));
});
afterEach(() => vi.unstubAllGlobals());

function Line({ text }) {
  return <p>{useTr()(text)}</p>;
}
const mount = () => renderWithProviders(<Localized id="t1" part="overview" sig="a"><Line text="Road repair" /><Line text="Pay the EMD" /></Localized>);

it('asks the server nothing while results are in English', () => {
  mount();
  expect(screen.getByText('Road repair')).toBeInTheDocument();
  expect(calls).toHaveLength(0);
});

it('shows the translated lines, leaves the others in English and asks for the rest', async () => {
  reply = () => json({ language: 'mr', texts: { 'Road repair': 'रस्ता दुरुस्ती' }, left: 1 });
  mount();
  await userEvent.selectOptions(screen.getByLabelText('Show in'), 'mr');
  expect(await screen.findByText('रस्ता दुरुस्ती')).toBeInTheDocument();
  expect(screen.getByText('Pay the EMD')).toBeInTheDocument();
  expect(calls[0]).toEqual([expect.stringContaining('/api/tenders/t1/localized'), { part: 'overview', language: 'mr' }]);
  reply = () => json({ language: 'mr', texts: { 'Road repair': 'रस्ता दुरुस्ती', 'Pay the EMD': 'EMD भरा' }, left: 0 });
  await userEvent.click(screen.getByRole('button', { name: 'Translate 1 more line' }));
  expect(await screen.findByText('EMD भरा')).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText('Show in'), 'en');
  expect(screen.getByText('Road repair')).toBeInTheDocument();
});

it('stays in English and offers another try when no AI is available', async () => {
  localStorage.setItem('bidbharo_results_lang', 'gu');
  reply = () => json({ detail: { code: 'ai_unavailable', message: 'AI is busy.' } }, 503);
  mount();
  await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('AI is busy. Shown in English for now.'), { timeout: 8000 });
  expect(screen.getByText('Road repair')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Try again' })).toBeInTheDocument();
}, 10000);
