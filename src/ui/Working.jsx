// What the user sees while something takes time: words, time spent, time left and a bar. Never a bare spinner.
import { useEffect, useRef, useState } from 'react';
import { tx } from '../lib/i18n';
import { formatSpan, guess, learnSpan, usualSeconds } from '../lib/waiting';

/** Seconds since `running` became true (or since `from` seconds before now), ticking once a second. */
export function useElapsed(running = true, from = 0) {
  const [seconds, setSeconds] = useState(from);
  useEffect(() => {
    if (!running) return undefined;
    const began = Date.now() - from * 1000;
    const tick = () => setSeconds((Date.now() - began) / 1000);
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [running, from]);
  return running ? seconds : 0;
}

/** "Thinking… 12 s": for work whose length nobody can know. */
export function Thinking({ label = tx('Thinking…'), className = '' }) {
  const seconds = useElapsed();
  return (
    <span className={`thinking ${className}`}>
      <span role="status">{label}</span>
      {seconds >= 2 && <span className="num thinking-time" aria-hidden="true">{formatSpan(seconds)}</span>}
    </span>
  );
}

/**
 * A bar with the time spent and the time left.
 * `progress`: what the server reports ({ percent, elapsed_seconds, eta_seconds }). Without it the bar follows how long
 * this `kind` of work usually takes in this browser, and slows down before the end instead of pretending to be done.
 */
export function Working({ label, kind = 'other', progress, note, className = '' }) {
  const local = useElapsed();
  const localRef = useRef(0);
  useEffect(() => { localRef.current = local; }, [local]);
  useEffect(() => () => learnSpan(kind, localRef.current), [kind]);

  const known = progress && typeof progress.percent === 'number';
  const since = useElapsed(true, known ? progress.elapsed_seconds || 0 : 0);
  const g = guess(local, usualSeconds(kind));
  const spent = known ? since : local;
  const drift = known ? Math.max(0, since - (progress.elapsed_seconds || 0)) : 0;
  const left = known ? (progress.eta_seconds == null ? null : Math.max(1, progress.eta_seconds - drift)) : g.left;
  // Between two reports the bar keeps moving at the speed the time left implies.
  const now = known
    ? Math.min(97, left == null ? progress.percent : progress.percent + ((100 - progress.percent) * drift) / (drift + left))
    : g.percent;
  const [percent, setPercent] = useState(now);
  if (now > percent) setPercent(now); // a corrected estimate never moves the bar back
  const leftText = left == null ? (known ? null : tx('Taking longer than usual')) : tx('about {time} left', { time: formatSpan(left, true) });

  return (
    <div className={`working ${className}`}>
      <p className="working-label" role="status">{label}</p>
      <div className="meter" role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(percent)} aria-valuetext={[`${Math.round(percent)}%`, leftText].filter(Boolean).join(', ')}>
        <span style={{ width: `${percent}%` }} />
      </div>
      <p className="working-time xsmall muted num" aria-hidden="true">
        <span>{Math.round(percent)}%{leftText && ` · ${leftText}`}</span>
        <span>{tx('{time} so far', { time: formatSpan(spent) })}</span>
      </p>
      {note && <p className="small muted">{note}</p>}
    </div>
  );
}
