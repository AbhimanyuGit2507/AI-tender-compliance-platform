import React from 'react';
import { useTheme } from '../../context/ThemeContext';

/**
 * BidBharo Official Logo Suite (Theme-Adaptive)
 * - variant="full": Crisp tight-cropped horizontal lockup (BB Mark + "BidBharo — AI TENDER DOCUMENTATION")
 *   switching automatically between light-mode navy wordmark and dark-mode high-contrast white wordmark.
 * - variant="mark": Square cropped BB emblem + swooshes for compact badges & mobile/collapsed rails.
 * - Optional 'light' / 'dark' forceTheme override (e.g. for permanently dark auth split panels).
 */
export function BidBharoLogo({
  variant = 'full', // 'full' | 'mark' | 'gavel' | 'contract' | 'shield' | 'spark'
  size = 36,
  height,
  showText = false,
  subtitle = 'AI Tender Documentation',
  forceTheme = null, // null | 'light' | 'dark'
  priority = false,
  className = '',
  style = {},
}) {
  const themeCtx = useTheme();
  const isLight = forceTheme ? forceTheme === 'light' : themeCtx?.resolvedTheme === 'light';

  if (variant === 'full' || (variant === 'mark' && showText)) {
    const h = height || size;
    const webpSrc = isLight ? '/bidbharo-logo-light.webp' : '/bidbharo-logo-dark.webp';
    const pngSrc = isLight ? '/bidbharo-logo-light.png' : '/bidbharo-logo-dark.png';
    return (
      <picture
        className={className}
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          flexShrink: 0,
          userSelect: 'none',
          ...style,
        }}
      >
        <source srcSet={webpSrc} type="image/webp" />
        <img
          src={pngSrc}
          alt="BidBharo — AI Tender Documentation"
          height={h}
          fetchPriority={priority ? 'high' : undefined}
          decoding="async"
          style={{
            height: h,
            width: 'auto',
            maxWidth: '100%',
            display: 'block',
            objectFit: 'contain',
          }}
        />
      </picture>
    );
  }

  if (variant === 'mark') {
    return (
      <picture
        className={className}
        style={{
          display: 'inline-flex',
          alignItems: 'center',
          justifyContent: 'center',
          width: size,
          height: size,
          flexShrink: 0,
          userSelect: 'none',
          ...style,
        }}
      >
        <source srcSet="/bidbharo-mark.webp" type="image/webp" />
        <img
          src="/bidbharo-mark.png"
          alt="BidBharo"
          width={size}
          height={size}
          fetchPriority={priority ? 'high' : undefined}
          decoding="async"
          style={{
            width: size,
            height: size,
            display: 'block',
            objectFit: 'contain',
          }}
        />
      </picture>
    );
  }

  const renderMark = () => {
    switch (variant) {
      // ─────────────────────────────────────────────────────────────
      // Concept 1: The Gavel 'B' Monogram
      // ─────────────────────────────────────────────────────────────
      case 'gavel':
      default:
        return (
          <svg
            width={size}
            height={size}
            viewBox="0 0 48 48"
            fill="none"
            xmlns="http://www.w3.org/2000/svg"
            style={{ flexShrink: 0 }}
          >
            <defs>
              <linearGradient id="bgGrad1" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stopColor="#013d8d" />
                <stop offset="100%" stopColor="#01255c" />
              </linearGradient>
              <linearGradient id="gavelOrange" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stopColor="#fd7702" />
                <stop offset="50%" stopColor="#ec4f01" />
                <stop offset="100%" stopColor="#d83d00" />
              </linearGradient>
              <filter id="glow1" x="-20%" y="-20%" width="140%" height="140%">
                <feDropShadow dx="0" dy="2" stdDeviation="3.5" floodColor="#ec4f01" floodOpacity="0.45" />
              </filter>
            </defs>
            <rect width="48" height="48" rx="12" fill="url(#bgGrad1)" stroke="rgba(0,169,243,0.35)" strokeWidth="1" />
            <path
              d="M12 10H27C32.5 10 37 14 37 19C37 22.3 35.2 25.1 32.5 26.5C36 28 38 31.3 38 35.5C38 41 33.5 45 28 45H12V10Z"
              fill="url(#gavelOrange)"
              filter="url(#glow1)"
            />
            <line x1="8" y1="36" x2="24" y2="20" stroke="#01255c" strokeWidth="4.5" strokeLinecap="round" />
            <rect
              x="18"
              y="13"
              width="14"
              height="7"
              rx="2.5"
              transform="rotate(45 18 13)"
              fill="#01255c"
            />
          </svg>
        );

      case 'contract':
        return (
          <svg
            width={size}
            height={size}
            viewBox="0 0 48 48"
            fill="none"
            xmlns="http://www.w3.org/2000/svg"
            style={{ flexShrink: 0 }}
          >
            <defs>
              <linearGradient id="docGrad" x1="0%" y1="0%" x2="0%" y2="100%">
                <stop offset="0%" stopColor="#00a9f3" />
                <stop offset="100%" stopColor="#013d8d" />
              </linearGradient>
              <linearGradient id="checkGrad" x1="0%" y1="100%" x2="100%" y2="0%">
                <stop offset="0%" stopColor="#299903" />
                <stop offset="50%" stopColor="#56b405" />
                <stop offset="100%" stopColor="#84d30a" />
              </linearGradient>
              <filter id="checkGlow" x="-20%" y="-20%" width="140%" height="140%">
                <feDropShadow dx="0" dy="2" stdDeviation="3" floodColor="#56b405" floodOpacity="0.4" />
              </filter>
            </defs>
            <rect width="48" height="48" rx="12" fill="#060b18" stroke="rgba(0,169,243,0.25)" strokeWidth="1" />
            <path
              d="M12 9C12 7.34 13.34 6 15 6H29L37 14V39C37 40.66 35.66 42 34 42H15C13.34 42 12 40.66 12 39V9Z"
              fill="none"
              stroke="url(#docGrad)"
              strokeWidth="3.2"
              strokeLinejoin="round"
            />
            <path d="M29 6V14H37" fill="none" stroke="#ec4f01" strokeWidth="3.2" strokeLinejoin="round" />
            <line x1="17" y1="17" x2="25" y2="17" stroke="#ffffff" strokeOpacity="0.5" strokeWidth="2.5" strokeLinecap="round" />
            <line x1="17" y1="23" x2="22" y2="23" stroke="#ffffff" strokeOpacity="0.5" strokeWidth="2.5" strokeLinecap="round" />
            <path
              d="M16 29L24 37L42 13"
              stroke="url(#checkGrad)"
              strokeWidth="4.2"
              strokeLinecap="round"
              strokeLinejoin="round"
              filter="url(#checkGlow)"
            />
          </svg>
        );

      case 'shield':
        return (
          <svg
            width={size}
            height={size}
            viewBox="0 0 48 48"
            fill="none"
            xmlns="http://www.w3.org/2000/svg"
            style={{ flexShrink: 0 }}
          >
            <defs>
              <linearGradient id="shieldBlue" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stopColor="#00a9f3" />
                <stop offset="100%" stopColor="#013d8d" />
              </linearGradient>
              <linearGradient id="shieldOrange" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stopColor="#fd7702" />
                <stop offset="100%" stopColor="#ec4f01" />
              </linearGradient>
              <filter id="shieldDrop" x="-20%" y="-20%" width="140%" height="140%">
                <feDropShadow dx="0" dy="2" stdDeviation="3" floodColor="#ec4f01" floodOpacity="0.3" />
              </filter>
            </defs>
            <rect width="48" height="48" rx="12" fill="#060b18" stroke="rgba(255,255,255,0.12)" strokeWidth="1" />
            <path d="M24 6L10 14V34L24 42V6Z" fill="none" stroke="url(#shieldBlue)" strokeWidth="3.4" strokeLinejoin="round" />
            <path d="M15 17H21C22.66 17 24 18.34 24 20C24 21.66 22.66 23 21 23H15V17Z" fill="url(#shieldBlue)" fillOpacity="0.9" />
            <path d="M15 25H22C23.66 25 25 26.34 25 28C25 29.66 23.66 31 22 31H15V25Z" fill="url(#shieldBlue)" fillOpacity="0.9" />
            <path d="M24 6L38 14V34L24 42" fill="none" stroke="url(#shieldOrange)" strokeWidth="3.4" strokeLinejoin="round" filter="url(#shieldDrop)" />
            <path d="M27 24L35 15M27 24L35 33" stroke="url(#shieldOrange)" strokeWidth="3.8" strokeLinecap="round" />
          </svg>
        );

      case 'spark':
        return (
          <svg
            width={size}
            height={size}
            viewBox="0 0 48 48"
            fill="none"
            xmlns="http://www.w3.org/2000/svg"
            style={{ flexShrink: 0 }}
          >
            <defs>
              <linearGradient id="speedOrange" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stopColor="#fd7702" />
                <stop offset="100%" stopColor="#ec4f01" />
              </linearGradient>
              <linearGradient id="sparkGold" x1="0%" y1="0%" x2="100%" y2="100%">
                <stop offset="0%" stopColor="#00ccfc" />
                <stop offset="100%" stopColor="#0362ce" />
              </linearGradient>
              <filter id="sparkGlow" x="-20%" y="-20%" width="140%" height="140%">
                <feDropShadow dx="0" dy="1" stdDeviation="3" floodColor="#00a9f3" floodOpacity="0.5" />
              </filter>
            </defs>
            <rect width="48" height="48" rx="12" fill="#060b18" stroke="rgba(255,255,255,0.12)" strokeWidth="1" />
            <path d="M8 12L15 12C20 12 23 14.5 22 19C21 22.5 18 24 15 24H9L8 12Z" fill="url(#speedOrange)" />
            <path d="M9 24L16 24C21 24 24 26.5 23 31.5C22 36 18 38 12 38H5L9 24Z" fill="url(#speedOrange)" />
            <path d="M26 23L38 12H31L23 23" fill="url(#speedOrange)" />
            <path d="M25 24L37 38H30L21 27" fill="url(#speedOrange)" />
            <path d="M25 8L20 22H27L22 34L32 18H25L28 8H25Z" fill="url(#sparkGold)" filter="url(#sparkGlow)" />
          </svg>
        );
    }
  };

  if (!showText) {
    return <span className={`inline-flex items-center ${className}`} style={style}>{renderMark()}</span>;
  }

  return (
    <div
      className={`inline-flex items-center gap-2.5 ${className}`}
      style={{ userSelect: 'none', cursor: 'pointer', ...style }}
    >
      {renderMark()}
      <div style={{ display: 'flex', flexDirection: 'column', lineHeight: 1 }}>
        <div style={{ display: 'flex', alignItems: 'baseline', gap: 1 }}>
          <span
            style={{
              fontFamily: 'var(--font-display)',
              fontSize: size * 0.48,
              fontWeight: 800,
              letterSpacing: '-0.035em',
              color: 'var(--text-primary)',
            }}
          >
            Bid
          </span>
          <span
            style={{
              fontFamily: 'var(--font-display)',
              fontSize: size * 0.48,
              fontWeight: 800,
              letterSpacing: '-0.035em',
              color: 'var(--accent-orange)',
            }}
          >
            Bharo
          </span>
        </div>
        {subtitle && (
          <span
            style={{
              fontSize: Math.max(9, size * 0.25),
              fontWeight: 700,
              color: 'var(--accent-primary)',
              textTransform: 'uppercase',
              letterSpacing: '0.06em',
              marginTop: 2,
            }}
          >
            {subtitle}
          </span>
        )}
      </div>
    </div>
  );
}

export const BidKaroLogo = BidBharoLogo;
export default BidBharoLogo;
