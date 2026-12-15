import { act, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import HeroCarousel from './HeroCarousel';

const mockMedia = (reduced) => {
  window.matchMedia = vi.fn().mockReturnValue({ matches: reduced, addEventListener() {}, removeEventListener() {} });
};

describe('HeroCarousel', () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it('marks the first image as the only high-priority one and hides all from assistive tech', () => {
    mockMedia(false);
    const { container } = render(<HeroCarousel />);
    act(() => { vi.advanceTimersByTime(1500); });
    const imgs = [...container.querySelectorAll('img')];
    expect(imgs).toHaveLength(4);
    expect(imgs.filter((i) => i.getAttribute('fetchpriority') === 'high')).toHaveLength(1);
    expect(imgs[0].getAttribute('fetchpriority')).toBe('high');
    expect(container.firstChild).toHaveAttribute('aria-hidden', 'true');
    imgs.forEach((i) => expect(i).toHaveAttribute('alt', ''));
  });

  it('advances slides on a timer', () => {
    mockMedia(false);
    const { container } = render(<HeroCarousel />);
    act(() => { vi.advanceTimersByTime(1200); });
    act(() => { vi.advanceTimersByTime(7000); });
    expect(container.querySelectorAll('img')[1]).toHaveClass('is-active');
  });

  it('with reduced motion renders one static image and starts no timer', () => {
    mockMedia(true);
    const spy = vi.spyOn(globalThis, 'setInterval');
    const { container } = render(<HeroCarousel />);
    act(() => { vi.advanceTimersByTime(20000); });
    expect(container.querySelectorAll('img')).toHaveLength(1);
    expect(container.querySelector('img')).toHaveClass('is-active');
    expect(spy).not.toHaveBeenCalled();
  });
});
