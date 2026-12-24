import fs from 'node:fs';
import path from 'node:path';
import { act, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes, useNavigate } from 'react-router-dom';
import { parseAst } from 'rolldown/parseAst';
import { afterEach, describe, expect, it } from 'vitest';
import { AppLanguage } from '../app/AppLanguage';
import { formatSpan, readLabel } from './waiting';
import { closingInfo } from './format';
import { costState, costText } from './costState';
import { setAppLanguage, speak, tx, txCount } from './i18n';
import hi from './messages/hi.json';
import mr from './messages/mr.json';
import gu from './messages/gu.json';

const LANGUAGES = { hi, mr, gu };
const SCRIPT = { hi: /[\u0900-\u097F]/, mr: /[\u0900-\u097F]/, gu: /[\u0A80-\u0AFF]/ };
const slots = (text) => [...new Set(text.match(/\{\w+\}/g) || [])].sort();

/** Every English text the code hands to tx() or msg(). */
function textsInCode() {
  const found = new Set();
  const said = (n) => {
    if (n?.type === 'Literal') found.add(n.value);
    else if (n?.type === 'ConditionalExpression') { said(n.consequent); said(n.alternate); } else if (n?.type === 'LogicalExpression') said(n.right);
  };
  const walk = (n) => {
    if (!n || typeof n !== 'object') return;
    if (Array.isArray(n)) { n.forEach(walk); return; }
    if (n.type === 'CallExpression' && ['tx', 'msg'].includes(n.callee.name)) said(n.arguments[0]);
    Object.values(n).forEach(walk);
  };
  for (const file of fs.readdirSync('src', { recursive: true })) {
    if (/\.jsx?$/.test(file) && !/\.test\./.test(file)) walk(parseAst(fs.readFileSync(path.join('src', file), 'utf8'), { lang: 'jsx' }).body);
  }
  return found;
}

afterEach(() => { speak(null); localStorage.clear(); });

describe('the translated texts', () => {
  const inCode = textsInCode();

  it.each(Object.entries(LANGUAGES))('%s has every text, with the same values in it, and nothing left over', (code, texts) => {
    expect([...inCode].filter((t) => !texts[t])).toEqual([]);
    expect(Object.keys(texts).filter((t) => !inCode.has(t))).toEqual([]);
    for (const [en, said] of Object.entries(texts)) {
      expect(slots(said), en).toEqual(slots(en));
      // Only names and units may stay in Latin letters.
      if (!SCRIPT[code].test(said)) expect(['EMD', 'BOQ', 'GST', '{size} MB']).toContain(en);
    }
  });
});

describe('tx', () => {
  it('leaves English as it is, and puts values in after translating', () => {
    expect(tx('{n} credits', { n: '{x}' })).toBe('{x} credits');
    speak(hi);
    expect(tx('{open} in progress, {done} closed out.', { open: 3, done: 0 })).toBe('3 चालू, 0 पूरे हो चुके।');
    expect(tx('A text nobody translated')).toBe('A text nobody translated');
    expect(tx('constructor')).toBe('constructor');
  });

  it('keeps an element inside the translated sentence', () => {
    speak(mr);
    render(<p>{tx('No PDF yet? {part} instead.', { part: <a href="/find">{tx('Pick an open tender')}</a> })}</p>);
    expect(screen.getByRole('link', { name: 'खुले टेंडर निवडा' })).toBeInTheDocument();
  });

  it('says costs, deadlines and progress in the language', () => {
    speak(gu);
    expect(txCount(1200, 'credit')).toBe('1,200 ક્રેડિટ');
    expect(costText(costState('eligibility', { costs: { eligibility: 25 } }))).toBe('25 ક્રેડિટ, કામ ન થાય તો પરત');
    expect(closingInfo('2026-12-30T15:00:00', Date.parse('2026-12-24T10:00:00+05:30')).label).toBe('6 દિવસમાં બંધ થશે');
    expect(readLabel({ stage: 'pages', done: 2, total: 9, file: 1, files: 2 })).toBe('2 માંથી ફાઇલ 1. પાનાં વાંચીએ છીએ: 9 માંથી પાનું 3');
    expect(formatSpan(75)).toBe('1 મિનિટ 15 સે.');
  });
});

describe('AppLanguage', () => {
  let go;
  function Page() {
    go = useNavigate();
    return <h1>{tx('My tenders')}</h1>;
  }
  const open = async (at) => {
    await act(async () => {
      render(<MemoryRouter initialEntries={[at]}><AppLanguage><Routes><Route path="*" element={<Page />} /></Routes></AppLanguage></MemoryRouter>);
    });
  };

  it('changes the signed-in screens at once, and never the public pages', async () => {
    await open('/tenders');
    expect(await screen.findByText('My tenders')).toBeInTheDocument();
    await act(async () => setAppLanguage('hi'));
    expect(await screen.findByText('मेरे टेंडर')).toBeInTheDocument();
    expect(document.documentElement.lang).toBe('hi');
    await act(async () => go('/pricing'));
    expect(await screen.findByText('My tenders')).toBeInTheDocument();
    expect(document.documentElement.lang).toBe('en');
    await act(async () => go('/tenders/1/overview'));
    expect(await screen.findByText('मेरे टेंडर')).toBeInTheDocument();
  });

  it('ignores a language it does not have', async () => {
    localStorage.setItem('bidbharo_app_lang', 'toString');
    await open('/today');
    expect(await screen.findByText('My tenders')).toBeInTheDocument();
  });
});
