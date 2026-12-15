import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

// TenderPage is a lazy chunk that does not import screens.css, so shared rules it uses must live in the global ui.css.
const read = (p) => readFileSync(new URL(p, import.meta.url), 'utf8');

describe('global CSS', () => {
  it('ui.css owns .stage-select and .form-grid; screens.css does not', () => {
    const ui = read('./ui.css');
    const screens = read('../screens/screens.css');
    expect(ui).toMatch(/\.stage-select\b/);
    expect(ui).toMatch(/\.form-grid\b/);
    expect(screens).not.toMatch(/\.stage-select\b/);
    expect(screens).not.toMatch(/\.form-grid\b/);
  });
});
