import { useCallback, useEffect, useRef, useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { ArrowDown, ArrowUp, Check, ChevronLeft, ChevronRight, Copy, FileText, MessageSquareText, Mic, Square, Trash2, Volume2, X } from 'lucide-react';
import { Button, Dialog, ErrorState, IconButton, Skeleton, SkeletonList, useToast, Thinking } from '../../ui';
import { useCredits } from '../../data/hooks';
import { useAskMessages, useAskStream, useAskSuggestions, useClearAsk } from '../../data/ask';
import { useCan } from '../../data/platform';
import { costState, creditsText } from '../../lib/costState';
import { usePageImage } from './PdfSheet';
import { useOpenPage } from './pdfContext';
import { readResultsLanguage } from './Localized';
import { SHOWN_IN } from '../../lib/languages';
import { useDictation, useReadAloud } from '../../lib/speech';
import { EditorsOnly } from '../shared/ForEditors';
import { RichAnswer } from './RichAnswer';
import { msg, tx } from '../../lib/i18n';
import './ask.css';

const LANG_KEY = 'bidbharo_ask_lang';
const STAGE_TEXT = { searching: msg('Searching the tender…'), writing: msg('Writing the answer…'), checking: msg('Checking the answer against the tender…'), translating: msg('Writing it in your language…') };
const WIDE = '(min-width: 1100px)';

// How sure the server is of an answer; HIGH and older answers without the field say nothing extra.
const COMPARE_TEXT = {
  MEDIUM: msg('Compare with the tender’s words:'),
  LOW: msg('We left out a part the tender does not support. Compare the rest with the tender’s words:'),
};

const citeKey = (c) => `${c.doc_id || ''}|${c.page_number}|${c.snippet || ''}`;

export function AskTab({ t }) {
  const saved = useAskMessages(t.id);
  const { live, ask, stop, dismiss, busy } = useAskStream(t.id);
  const [source, setSource] = useState(null);
  const openPage = useOpenPage();
  const { toast } = useToast();
  const can = useCan();
  const navigate = useNavigate();
  const [lang, setLang] = useState(() => localStorage.getItem(LANG_KEY) || readResultsLanguage());
  const [draft, setDraft] = useState('');
  const [confirmClear, setConfirmClear] = useState(false);
  const clear = useClearAsk(t.id);
  const endRef = useRef(null);
  const pinned = useRef(true);
  const [showJump, setShowJump] = useState(false);
  const msgs = saved.data || [];
  const empty = msgs.length === 0 && !live;

  // Follow the answer only while the reader is at the bottom; never pull them back down.
  useEffect(() => {
    const el = endRef.current;
    if (!el || typeof IntersectionObserver === 'undefined') return undefined;
    const io = new IntersectionObserver(([e]) => {
      pinned.current = e.isIntersecting;
      setShowJump(!e.isIntersecting);
    }, { rootMargin: '0px 0px 160px 0px' });
    io.observe(el);
    return () => io.disconnect();
  }, [saved.isLoading, empty]);

  useEffect(() => {
    if (pinned.current && !empty) endRef.current?.scrollIntoView?.({ block: 'end' });
  }, [msgs.length, live?.text, live?.stage, empty]);

  const send = (text) => {
    const question = text.trim();
    if (question.length < 3 || busy || !can.edit) return;
    pinned.current = true;
    setDraft('');
    ask(question, lang);
  };

  // A question typed on the Overview is asked here, once: the state is cleared so that a reload does not ask it again.
  const { state, pathname } = useLocation();
  const handed = saved.isSuccess ? state?.ask : null;
  const sent = useRef(null);
  useEffect(() => {
    if (!handed || sent.current === handed) return;
    sent.current = handed;
    navigate(pathname, { replace: true, state: null });
    send(handed);
  });

  const problem = useCallback((message) => toast(message, 'error'), [toast]);
  const pickLang = (code) => {
    setLang(code);
    localStorage.setItem(LANG_KEY, code);
  };

  // Beside the chat on a wide screen, in the side sheet on a phone.
  const showSource = (c) => {
    if (c.where === 'boq') return navigate(`/tenders/${t.id}/boq`);
    if (window.matchMedia?.(WIDE).matches) setSource(c);
    else openPage(c.page_number, c.snippet, c.doc_id);
    return undefined;
  };

  if (saved.isLoading) return <SkeletonList rows={3} />;
  if (saved.isError) return <ErrorState title={tx('Your saved questions didn’t load.')} error={saved.error} onRetry={saved.refetch} />;

  const lastAnswer = [...msgs].reverse().find((m) => m.role === 'assistant');

  return (
    <div className={`ask${source ? ' has-source' : ''}`}>
      <section className="ask-main" aria-label={tx('Questions about this tender')}>
        {empty ? <Starters t={t} onPick={can.edit ? send : null} /> : (
          <>
            <div className="ask-tools">
              <span className="small muted">{tx('Answers come from this tender. Open the cited page before you rely on one.')}</span>
              {can.manage && <Button size="sm" variant="ghost" icon={Trash2} disabled={busy || !msgs.length} onClick={() => setConfirmClear(true)}>{tx('Clear')}</Button>}
            </div>
            <ol className="thread" aria-live="polite" aria-busy={busy}>
              {msgs.map((m) => (
                <li key={m.id} className={m.role === 'user' ? 'turn-q' : 'turn-a'}>
                  {m.role === 'user' ? m.text : (
                    <Answer m={m} active={source} onSource={showSource}>
                      {can.edit && m === lastAnswer && !live && m.followups?.length > 0 && (
                        <div className="followups" aria-label={tx('Ask next')}>
                          {m.followups.map((f) => <button key={f} type="button" className="followup" onClick={() => send(f)}>{f}</button>)}
                        </div>
                      )}
                    </Answer>
                  )}
                </li>
              ))}
              {live && <li className="turn-q">{live.question}</li>}
              {live && (
                <li className="turn-a">
                  {live.text && <RichAnswer text={live.text} count={null} onCite={() => {}} />}
                  {live.stage === 'failed' ? (
                    <div className="ask-failed" role="alert">
                      <p>{live.error}</p>
                      <div className="row">
                        <Button size="sm" onClick={() => ask(live.question, lang)}>{tx('Ask again')}</Button>
                        <Button size="sm" variant="ghost" onClick={() => { setDraft(live.question); dismiss(); }}>{tx('Edit question')}</Button>
                      </div>
                    </div>
                  ) : (
                    <p className="ask-stage"><span className="spinner" aria-hidden="true" /><Thinking label={tx(STAGE_TEXT[live.stage] || STAGE_TEXT.searching)} /></p>
                  )}
                </li>
              )}
            </ol>
          </>
        )}
        <div ref={endRef} className="ask-end" />
        {!can.edit ? <EditorsOnly /> : <Composer
          value={draft}
          onChange={setDraft}
          onSend={() => send(draft)}
          onStop={() => { stop(); toast(tx('Stopped here. The full answer will appear once it is ready.')); }}
          busy={busy}
          lang={lang}
          onLang={pickLang}
          onProblem={problem}
          jump={showJump && !empty ? () => endRef.current?.scrollIntoView({ block: 'end', behavior: 'smooth' }) : null}
        />}
      </section>

      {source && <SourcePane key={citeKey(source)} t={t} cite={source} onClose={() => setSource(null)} />}

      <Dialog
        open={confirmClear}
        onClose={() => setConfirmClear(false)}
        title={tx('Clear this conversation?')}
        description={tx('All questions and answers for this tender are deleted for everyone in your company. Credits already used are not returned.')}
        footer={(
          <>
            <Button variant="ghost" onClick={() => setConfirmClear(false)}>{tx('Keep it')}</Button>
            <Button
              variant="danger"
              loading={clear.isPending}
              onClick={() => clear.mutate(undefined, {
                onSuccess: () => { setConfirmClear(false); setSource(null); },
                onError: (e) => toast(e.message, 'error'),
              })}
            >
              {tx('Clear conversation')}
            </Button>
          </>
        )}
      />
    </div>
  );
}

function Starters({ t, onPick }) {
  const q = useAskSuggestions(t.id);
  return (
    <div className="ask-start">
      <MessageSquareText aria-hidden="true" />
      <h2>{tx('Ask this tender anything')}</h2>
      <p className="muted">{tx('Every answer shows the page it came from. If the tender doesn’t say, we tell you so and don’t charge.')}</p>
      {q.isLoading && <Skeleton h={120} />}
      {onPick && q.data?.length > 0 && (
        <ul className="starters">
          {q.data.map((s) => <li key={s}><button type="button" onClick={() => onPick(s)}>{s}</button></li>)}
        </ul>
      )}
    </div>
  );
}

function Answer({ m, active, onSource, children }) {
  const cites = m.citations || [];
  const [copied, setCopied] = useState(false);
  const aloud = useReadAloud(m.text, spokenIn(m));
  const compare = m.answered !== false && cites.length > 0 ? COMPARE_TEXT[m.confidence] : null;
  const copy = async () => {
    const pages = [...new Set(cites.map((c) => c.page_number).filter(Boolean))];
    const plain = m.text.replace(/\s?\[\d{1,2}\]/g, '').replace(/\*\*/g, '');
    try {
      await navigator.clipboard.writeText(pages.length ? `${plain}\n\n${tx('Tender page {page}', { page: pages.join(', ') })}` : plain);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch { /* clipboard blocked: the text is still selectable */ }
  };
  return (
    <>
      <RichAnswer text={m.text} count={cites.length} onCite={(i) => onSource(cites[i])} />
      {compare && <p className="compare">{tx(compare)}</p>}
      {cites.length > 0 && (
        <ol className={`sources${compare ? ' in-full' : ''}`} aria-label={tx('Sources')}>
          {cites.map((c, i) => (
            <li key={i}>
              <button type="button" className="source" aria-pressed={Boolean(active) && citeKey(active) === citeKey(c)} onClick={() => onSource(c)}>
                <span className="cite-num" aria-hidden="true">{i + 1}</span>
                <span className="source-text">
                  <span className="strong">{c.where === 'boq' ? c.clause_ref : <>{tx('Page {page}', { page: c.page_number })}{c.clause_ref ? `, ${c.clause_ref}` : ''}</>}</span>
                  {c.snippet && <span className="source-quote">{c.snippet}</span>}
                </span>
              </button>
            </li>
          ))}
        </ol>
      )}
      <div className="answer-foot">
        <button type="button" className="link-btn" onClick={copy}>{copied ? <Check aria-hidden="true" /> : <Copy aria-hidden="true" />}{copied ? tx('Copied') : tx('Copy')}</button>
        {aloud.can && <button type="button" className="link-btn" onClick={aloud.toggle}>{aloud.on ? <Square aria-hidden="true" /> : <Volume2 aria-hidden="true" />}{aloud.on ? tx('Stop') : tx('Listen')}</button>}
        {m.answered === false && <span className="xsmall muted">{tx('Not in the tender, so not charged')}</span>}
      </div>
      {children}
    </>
  );
}

/** An answer that could not be translated stays in English, and is read in English. */
const spokenIn = (m) => (!m.language || (m.language !== 'hinglish' && !/[\u0900-\u0dff]/.test(m.text)) ? 'en' : m.language);

function Composer({ value, onChange, onSend, onStop, busy, lang, onLang, onProblem, jump }) {
  const credits = useCredits();
  const cost = costState('question', { costs: { question: 1, ...credits.data?.costs } });
  const ref = useRef(null);
  const voice = useDictation(lang, onChange, onProblem);
  const { cancel } = voice;
  useEffect(() => { if (busy) cancel(); }, [busy, cancel]); // also when a suggested question was picked
  const submit = () => { cancel(); onSend(); };

  // Grow with the question, up to six lines.
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    el.style.height = 'auto';
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [value]);

  const onKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      submit();
    }
  };

  return (
    <div className="composer-wrap">
      {jump && <button type="button" className="jump" onClick={jump}><ArrowDown aria-hidden="true" />{tx('Latest')}</button>}
      <form className="composer" onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <label htmlFor="ask-input" className="visually-hidden">{tx('Your question')}</label>
        <textarea
          id="ask-input"
          ref={ref}
          rows={1}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          onKeyDown={onKeyDown}
          placeholder={voice.on ? tx('Listening…') : tx('Ask about this tender')}
          maxLength={2000}
        />
        <div className="composer-row">
          <select className="select stage-select" aria-label={tx('Answer language')} value={lang} onChange={(e) => onLang(e.target.value)}>
            {SHOWN_IN.map((l) => <option key={l.code} value={l.code}>{l.native}</option>)}
          </select>
          {voice.can && !busy && (
            <button type="button" className={`mic${voice.on ? ' is-on' : ''}`} aria-pressed={voice.on} aria-label={voice.on ? tx('Stop listening') : tx('Speak your question')} title={tx('Your browser turns your speech into text')} onClick={() => (voice.on ? voice.stop() : voice.start(value.trim()))}>
              {voice.on ? <Square aria-hidden="true" /> : <Mic aria-hidden="true" />}
            </button>
          )}
          {cost.credits != null && <span className="composer-cost">{creditsText(cost.credits)}<span className="hide-phone">{tx(', only if the tender answers it')}</span></span>}
          {busy
            ? <button type="button" className="send" aria-label={tx('Stop')} onClick={onStop}><Square aria-hidden="true" /></button>
            : <button type="submit" className="send" aria-label={tx('Ask')} disabled={value.trim().length < 3}><ArrowUp aria-hidden="true" /></button>}
        </div>
      </form>
    </div>
  );
}

/** The cited page beside the answer. */
function SourcePane({ t, cite, onClose }) {
  const [page, setPage] = useState(cite.page_number);
  const onCited = page === cite.page_number;
  const { img, retry } = usePageImage(t.id, page, onCited ? cite.snippet : undefined, true, cite.doc_id);
  return (
    <aside className="source-pane" aria-label={tx('Tender page {page}', { page })}>
      <header>
        <FileText aria-hidden="true" />
        <span className="strong grow">{t.pageCount ? tx('Page {page} of {total}', { page, total: t.pageCount }) : tx('Page {page}', { page })}</span>
        <IconButton label={tx('Previous page')} icon={ChevronLeft} disabled={page <= 1} onClick={() => setPage(page - 1)} />
        <IconButton label={tx('Next page')} icon={ChevronRight} disabled={Boolean(t.pageCount) && page >= t.pageCount} onClick={() => setPage(page + 1)} />
        <IconButton label={tx('Close page')} icon={X} onClick={onClose} />
      </header>
      {cite.snippet && onCited && <blockquote>{cite.snippet}</blockquote>}
      <div className="source-page">
        {img.loading && <Skeleton h={560} />}
        {img.error && <ErrorState title={tx('This page didn’t load.')} error={img.error} onRetry={retry} />}
        {img.url && <img className="pdf-page" src={img.url} alt={tx('Tender page {page}', { page })} />}
      </div>
    </aside>
  );
}
