import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { speak } from './i18n';
import hi from './messages/hi.json';
import { useDictation } from './speech';

let mic;
class Mic {
  constructor() { mic = this; this.abort = vi.fn(() => this.onend?.()); this.stop = vi.fn(); this.start = vi.fn(); }
}
const heard = (text) => ({ results: [[{ transcript: text }]] });

describe('asking by voice', () => {
  afterEach(() => { delete window.webkitSpeechRecognition; speak(null); });
  const listen = (onText = vi.fn(), onProblem = vi.fn()) => {
    window.webkitSpeechRecognition = Mic;
    return { onText, onProblem, hook: renderHook(() => useDictation('hi', onText, onProblem)) };
  };

  it('adds to what is already typed', () => {
    const { onText, hook } = listen();
    act(() => hook.result.current.start('Clause 4.2'));
    act(() => mic.onresult(heard('turnover kitna')));
    expect(onText).toHaveBeenLastCalledWith('Clause 4.2 turnover kitna');
  });

  it('hears nothing more once the question is sent', () => {
    const { onText, hook } = listen();
    act(() => hook.result.current.start(''));
    act(() => hook.result.current.cancel());
    expect(mic.abort).toHaveBeenCalled();
    expect(mic.onresult).toBeNull();
    expect(hook.result.current.on).toBe(false);
    expect(onText).not.toHaveBeenCalled();
  });

  it('says a problem in the language of the app', () => {
    const { onProblem, hook } = listen();
    speak(hi);
    act(() => hook.result.current.start(''));
    act(() => mic.onerror({ error: 'no-speech' }));
    expect(onProblem.mock.calls[0][0]).toMatch(/सुनाई/);
  });
});
