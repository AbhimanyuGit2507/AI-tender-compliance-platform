// Speaking a question and hearing an answer, with what the browser already has. Nothing is shown where it is missing.
import { useCallback, useEffect, useRef, useState } from 'react';
import { speechCode } from './languages';

const Recognition = () => (typeof window === 'undefined' ? null : window.SpeechRecognition || window.webkitSpeechRecognition || null);
const PROBLEM = {
  'not-allowed': 'The microphone is blocked. Allow it for this site in your browser, then try again.',
  'service-not-allowed': 'The microphone is blocked. Allow it for this site in your browser, then try again.',
  'audio-capture': 'No microphone was found.',
  'no-speech': 'We didn’t hear anything. Try again.',
  'language-not-supported': 'Your browser can’t listen in this language. Type your question instead.',
};

/** { can, on, start, stop }: start() listens in `language` and gives the text so far to onText. */
export function useDictation(language, onText, onProblem) {
  const [on, setOn] = useState(false);
  const live = useRef(null);
  useEffect(() => () => live.current?.abort(), []);

  const start = useCallback(() => {
    const R = Recognition();
    if (!R || live.current) return;
    const r = new R();
    r.lang = speechCode(language);
    r.interimResults = true;
    r.onresult = (e) => onText([...e.results].map((x) => x[0].transcript).join(' ').replace(/\s+/g, ' ').trim());
    r.onerror = (e) => { if (e.error !== 'aborted') onProblem(PROBLEM[e.error] || 'Your browser could not listen. Type your question instead.'); };
    r.onend = () => { live.current = null; setOn(false); };
    live.current = r;
    try {
      r.start();
      setOn(true);
    } catch {
      live.current = null;
      onProblem('Your browser could not listen. Type your question instead.');
    }
  }, [language, onText, onProblem]);
  const stop = useCallback(() => live.current?.stop(), []);
  return { can: Boolean(Recognition()), on, start, stop };
}

const plain = (text) => text.replace(/\s?\[\d{1,2}\]/g, '').replace(/[*#|]/g, ' ').replace(/\s+/g, ' ').trim();

function useVoices() {
  const synth = typeof window === 'undefined' ? null : window.speechSynthesis;
  const [voices, setVoices] = useState(() => synth?.getVoices() || []);
  useEffect(() => {
    if (!synth?.addEventListener) return undefined;
    const load = () => setVoices(synth.getVoices());
    synth.addEventListener('voiceschanged', load);
    return () => synth.removeEventListener('voiceschanged', load);
  }, [synth]);
  return voices;
}

/** { can, on, toggle }: reads one text aloud. `can` is false when the device has no voice for the language. */
export function useReadAloud(text, language) {
  const [on, setOn] = useState(false);
  const speaking = useRef(false);
  const voices = useVoices();
  const code = speechCode(language).slice(0, 2);
  const voice = voices.find((v) => v.lang.replace('_', '-') === speechCode(language)) || voices.find((v) => v.lang.slice(0, 2) === code);
  const end = useCallback(() => { speaking.current = false; setOn(false); }, []);
  useEffect(() => () => { if (speaking.current) window.speechSynthesis.cancel(); }, []);

  const toggle = useCallback(() => {
    window.speechSynthesis.cancel();
    if (speaking.current) return end();
    const u = new SpeechSynthesisUtterance(plain(text));
    u.voice = voice;
    u.lang = voice.lang;
    u.onend = end;
    u.onerror = end;
    speaking.current = true;
    setOn(true);
    return window.speechSynthesis.speak(u);
  }, [text, voice, end]);
  return { can: Boolean(voice), on, toggle };
}
