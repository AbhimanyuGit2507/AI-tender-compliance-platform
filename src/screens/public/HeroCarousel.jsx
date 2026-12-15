import { useEffect, useState } from 'react';

const CLOSING = {
  src: '/landing/closing.webp',
  srcSet: '/landing/closing-960.webp 960w, /landing/closing.webp 1600w',
};

const SLIDES = [1, 2, 3, 4].map((n) => ({
  src: `/landing/hero-${n}.webp`,
  srcSet: `/landing/hero-${n}-960.webp 960w, /landing/hero-${n}.webp 1600w`,
}));

const INTERVAL_MS = 7000;

function prefersReducedMotion() {
  return typeof window !== 'undefined' && Boolean(window.matchMedia?.('(prefers-reduced-motion: reduce)').matches);
}

/**
 * Decorative crossfading backdrop. Slide 1 is the LCP image; the rest mount after first paint. `still` renders one lazy image, no timers.
 * With reduced motion it stays on slide 1 and never starts a timer.
 */
export default function HeroCarousel({ className = '', still = false }) {
  const [reduced] = useState(() => still || prefersReducedMotion());
  const [ready, setReady] = useState(false);
  const [active, setActive] = useState(0);

  useEffect(() => {
    if (reduced) return undefined;
    const t = setTimeout(() => setReady(true), 1200);
    return () => clearTimeout(t);
  }, [reduced]);

  useEffect(() => {
    if (!ready || reduced) return undefined;
    const id = setInterval(() => {
      if (!document.hidden) setActive((i) => (i + 1) % SLIDES.length);
    }, INTERVAL_MS);
    return () => clearInterval(id);
  }, [ready, reduced]);

  if (still) {
    const s = CLOSING;
    return (
      <div className={`lp-carousel ${className}`.trim()} aria-hidden="true">
        <img className="is-active" src={s.src} srcSet={s.srcSet} sizes="100vw" alt="" width="1600" height="900" decoding="async" loading="lazy" fetchPriority="low" />
        <div className="lp-carousel-shade" />
      </div>
    );
  }

  return (
    <div className={`lp-carousel ${className}`.trim()} aria-hidden="true">
      {SLIDES.map((s, i) => (i === 0 || ready) && (
        <img
          key={s.src}
          className={i === active ? 'is-active' : undefined}
          src={s.src}
          srcSet={s.srcSet}
          sizes="100vw"
          alt=""
          width="1600"
          height="900"
          decoding="async"
          fetchPriority={i === 0 ? 'high' : 'low'}
          loading={i === 0 ? 'eager' : 'lazy'}
        />
      ))}
      <div className="lp-carousel-shade" />
    </div>
  );
}
