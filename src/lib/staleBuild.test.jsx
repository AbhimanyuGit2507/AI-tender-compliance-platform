import { beforeEach, expect, test, vi } from 'vitest';
import { reloadOnStaleBuild } from './staleBuild';

beforeEach(() => sessionStorage.clear());

test('a missing page file reloads the page once, then lets the error show', () => {
  const target = new EventTarget();
  const reload = vi.fn();
  reloadOnStaleBuild(target, reload);
  const fire = () => {
    const event = new Event('vite:preloadError', { cancelable: true });
    target.dispatchEvent(event);
    return event.defaultPrevented;
  };
  expect(fire()).toBe(true);
  expect(fire()).toBe(false);
  expect(reload).toHaveBeenCalledTimes(1);
});
