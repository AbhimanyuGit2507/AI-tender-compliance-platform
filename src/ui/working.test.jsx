import { act, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Button, Thinking, Working } from './index';
import { bidFileLabel, formatSpan, guess, learnSpan, readLabel, readStep, usualSeconds } from '../lib/waiting';

describe('waiting words', () => {
  it('writes time as people say it', () => {
    expect([8, 75, 120, 3700].map((s) => formatSpan(s))).toEqual(['8 s', '1 min 15 s', '2 min', '1 h 1 min']);
    expect([0.4, 23, 58, 70, 130].map((s) => formatSpan(s, true))).toEqual(['1 s', '25 s', '1 min', '1 min', '2 min']);
  });
  it('names what a read is doing', () => {
    expect(readLabel({ stage: 'pages', done: 7, total: 14, file: 1, files: 1 })).toBe('Reading pages: page 8 of 14');
    expect(readLabel({ stage: 'facts', done: 6, total: 6, file: 2, files: 3 })).toBe('File 2 of 3. Finding dates, amounts and requirements: part 6 of 6');
    expect(readLabel({ stage: 'retry', done: 0, total: 0 })).toMatch(/AI is busy/);
    expect(readLabel(null, 2)).toBe('Waiting for 2 other files to be read first');
    expect(readLabel(null)).toBe('Starting to read');
    expect(bidFileLabel(null)).toBe('Making your bid file');
    expect(['pages', 'scans', 'facts', 'index', undefined].map(readStep)).toEqual([1, 1, 2, 3, 1]);
  });
  it('a guessed bar grows, never ends by itself, and stops promising after the usual time', () => {
    const at = [0, 5, 10, 20, 500].map((s) => guess(s, 10));
    expect(at.map((g) => g.percent)).toEqual([...at.map((g) => g.percent)].sort((a, b) => a - b));
    expect(at[4].percent).toBeLessThan(97);
    expect([at[1].left, at[3].left]).toEqual([5, null]);
  });
  it('learns how long things take in this browser', () => {
    localStorage.clear();
    [40, 42, 300].forEach((s) => learnSpan('bid_file', s));
    learnSpan('bid_file', 0.2);
    expect(usualSeconds('bid_file')).toBe(42);
  });
});

describe('Working and Thinking', () => {
  beforeEach(() => { vi.useFakeTimers(); localStorage.clear(); });
  afterEach(() => vi.useRealTimers());
  const later = (ms) => act(() => { vi.advanceTimersByTime(ms); });

  it('shows the server’s progress and keeps moving between two reports', () => {
    const progress = { percent: 40, elapsed_seconds: 60, eta_seconds: 90 };
    render(<Working label="Reading pages" kind="read" progress={progress} />);
    const bar = screen.getByRole('progressbar', { name: 'Reading pages' });
    expect(Number(bar.getAttribute('aria-valuenow'))).toBe(40);
    expect(screen.getByText('1 min so far')).toBeTruthy();
    expect(bar.getAttribute('aria-valuetext')).toMatch(/about 2 min left/);
    later(10_000);
    expect(Number(bar.getAttribute('aria-valuenow'))).toBeGreaterThan(40);
    expect(screen.getByText('1 min 10 s so far')).toBeTruthy();
  });

  it('without a report it follows the usual time, then says it is taking longer', () => {
    render(<Working label="Checking" kind="eligibility" />);
    later(3000);
    expect(screen.getByText(/about 9 s left/)).toBeTruthy();
    later(20_000);
    expect(screen.getByText(/Taking longer than usual/)).toBeTruthy();
  });

  it('thinking shows the time spent, and a busy button says what it does', () => {
    render(<><Thinking /><Button loading busyLabel="Making bid file…" cost={60}>Make bid file</Button></>);
    later(12_000);
    expect(screen.getByText('Thinking…')).toBeTruthy();
    expect(screen.getAllByText('12 s')).toHaveLength(2);
    expect(screen.getByRole('button').textContent).toContain('Making bid file…');
    expect(screen.getByRole('button').textContent).not.toContain('60');
  });
});
