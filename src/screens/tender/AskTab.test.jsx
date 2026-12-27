import { act, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/render';
import { AskTab } from './AskTab';
import { PdfCtx } from './pdfContext';
import { toBlocks } from './RichAnswer';

const T = { id: 't1', pageCount: 40 };
const CITE = { page_number: 14, clause_ref: 'Cl. 3.2', snippet: 'EMD of Rs 5,00,000 shall be paid', doc_id: 'd1', bbox: null };
const sse = (events) => new Response(
  events.map(([type, data]) => `event: ${type}\ndata: ${JSON.stringify(data)}\n\n`).join(''),
  { status: 200, headers: { 'content-type': 'text/event-stream' } },
);
const json = (body, status = 200) => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });

let stream;
let saved;
let calls;
beforeEach(() => {
  saved = [];
  calls = [];
  stream = () => sse([]);
  vi.stubGlobal('fetch', vi.fn(async (url, init = {}) => {
    calls.push([url, init]);
    if (url.endsWith('/messages')) return init.method === 'DELETE' ? json({ deleted: 2 }) : json({ items: saved });
    if (url.endsWith('/suggestions')) return json({ items: ['How much is the EMD?'] });
    if (url.endsWith('/stream')) return stream();
    return json({});
  }));
});
afterEach(() => vi.unstubAllGlobals());

const mount = (openPage = vi.fn()) => {
  renderWithProviders(<PdfCtx.Provider value={openPage}><AskTab t={T} /></PdfCtx.Provider>);
  return openPage;
};

describe('AskTab', () => {
  it('asks a suggested question, shows the final answer and opens the cited page', async () => {
    stream = () => sse([
      ['status', { stage: 'writing' }],
      ['delta', { text: 'The EMD is wrong draft' }],
      ['done', { message_id: 'm1', answer: 'The EMD is **Rs 5 lakh** [1]. Ignore [7].', answered: true, citations: [CITE], followups: ['Is there MSE relief?'], credits_deducted: 1 }],
    ]);
    const openPage = mount();
    await userEvent.click(await screen.findByRole('button', { name: 'How much is the EMD?' }));
    expect(await screen.findByText('Rs 5 lakh')).toBeInTheDocument();
    expect(screen.queryByText(/wrong draft/)).toBeNull();
    expect(screen.queryByText(/\[7\]/)).toBeNull(); // a marker with no source behind it is never shown
    expect(screen.getByRole('button', { name: 'Is there MSE relief?' })).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Show source 1' }));
    expect(openPage).toHaveBeenCalledWith(14, CITE.snippet, 'd1');
  });

  it('a BOQ row is named as such and does not open a page', async () => {
    saved = [{ id: 'a', role: 'user', text: 'How much excavation?' },
      { id: 'b', role: 'assistant', text: '86,000 cum [1].', answered: true, citations: [{ page_number: null, clause_ref: 'BOQ item 2.01', snippet: 'Trench excavation', where: 'boq' }] }];
    const openPage = mount();
    await userEvent.click(await screen.findByRole('button', { name: /BOQ item 2\.01/ }));
    expect(openPage).not.toHaveBeenCalled();
    expect(screen.queryByText(/Page null/)).toBeNull();
  });

  it.each([['MEDIUM', /^Compare with the tender’s words/], ['LOW', /^We left out a part/], ['HIGH', null], [undefined, null]])(
    'an answer that is %s asks the reader to compare only when it is not certain', async (confidence, line) => {
      saved = [{ id: 'a', role: 'user', text: 'EMD?' }, { id: 'b', role: 'assistant', text: 'Rs 5 lakh [1].', answered: true, confidence, citations: [CITE] }];
      mount();
      expect(await screen.findByText(CITE.snippet)).toBeInTheDocument();
      if (line) expect(screen.getByText(line)).toBeInTheDocument();
      else expect(screen.queryByText(/tender’s words/)).toBeNull();
    },
  );

  it('says when the tender has no answer and that it was not charged', async () => {
    saved = [
      { id: 'a', role: 'user', text: 'Is there a canteen?' },
      { id: 'b', role: 'assistant', text: 'The tender does not mention a canteen.', citations: [], followups: [], answered: false },
    ];
    mount();
    expect(await screen.findByText('Not in the tender, so not charged')).toBeInTheDocument();
  });

  it('keeps the question and offers a retry when the answer fails', async () => {
    stream = () => sse([['error', { code: 'ai_unavailable', detail: 'The AI service is busy.', refunded: true }]]);
    mount();
    await userEvent.type(await screen.findByLabelText('Your question'), 'What is the EMD?{Enter}');
    expect(await screen.findByRole('alert')).toHaveTextContent('The AI service is busy. You were not charged.');
    await userEvent.click(screen.getByRole('button', { name: 'Edit question' }));
    expect(screen.getByLabelText('Your question')).toHaveValue('What is the EMD?');
  });

  it('shows the server reason when a question is refused before it starts', async () => {
    stream = () => json({ detail: { code: 'still_reading', message: 'We are still reading this tender.' } }, 409);
    mount();
    await userEvent.type(await screen.findByLabelText('Your question'), 'What is the EMD?{Enter}');
    expect(await screen.findByRole('alert')).toHaveTextContent('We are still reading this tender.');
  });

  it('Shift+Enter adds a line and does not send; the chosen language is sent', async () => {
    mount();
    const box = await screen.findByLabelText('Your question');
    await userEvent.type(box, 'first{Shift>}{Enter}{/Shift}second');
    expect(box).toHaveValue('first\nsecond');
    expect(calls.some(([u]) => u.endsWith('/stream'))).toBe(false);
    await userEvent.selectOptions(screen.getByLabelText('Answer language'), 'gu');
    await userEvent.click(screen.getByRole('button', { name: 'Ask' }));
    await waitFor(() => expect(calls.some(([u]) => u.endsWith('/stream'))).toBe(true));
    expect(JSON.parse(calls.find(([u]) => u.endsWith('/stream'))[1].body)).toEqual({ question: 'first\nsecond', language: 'gu' });
  });

  it('writes down a spoken question in the chosen language, and offers no microphone without one', async () => {
    mount();
    await screen.findByLabelText('Your question');
    expect(screen.queryByRole('button', { name: 'Speak your question' })).toBeNull();
    let rec;
    vi.stubGlobal('SpeechRecognition', class { constructor() { rec = this; } start() {} stop() { this.onend(); } abort() {} });
    await userEvent.selectOptions(screen.getByLabelText('Answer language'), 'ta');
    await userEvent.click(screen.getByRole('button', { name: 'Speak your question' }));
    expect(rec.lang).toBe('ta-IN');
    act(() => rec.onresult({ results: [[{ transcript: 'EMD எவ்வளவு' }]] }));
    expect(screen.getByLabelText('Your question')).toHaveValue('EMD எவ்வளவு');
    await userEvent.click(screen.getByRole('button', { name: 'Stop listening' }));
    expect(screen.getByRole('button', { name: 'Speak your question' })).toBeInTheDocument();
  });

  it('clears the conversation only after confirmation', async () => {
    saved = [{ id: 'a', role: 'user', text: 'Old question' }, { id: 'b', role: 'assistant', text: 'Old answer', citations: [] }];
    mount();
    await userEvent.click(await screen.findByRole('button', { name: 'Clear' }));
    expect(calls.some(([, i]) => i.method === 'DELETE')).toBe(false);
    await userEvent.click(screen.getByRole('button', { name: 'Clear conversation' }));
    await waitFor(() => expect(screen.queryByText('Old answer')).toBeNull());
  });
});

describe('toBlocks', () => {
  it('reads paragraphs, lists and tables', () => {
    const b = toBlocks('Intro\nline two\n\n- a\n- b\n\n| Item | Amount |\n|---|---|\n| EMD | Rs 5 lakh |');
    expect(b.map((x) => x.type)).toEqual(['p', 'ul', 'table']);
    expect(b[2]).toMatchObject({ head: true, items: [['Item', 'Amount'], ['EMD', 'Rs 5 lakh']] });
  });
});
