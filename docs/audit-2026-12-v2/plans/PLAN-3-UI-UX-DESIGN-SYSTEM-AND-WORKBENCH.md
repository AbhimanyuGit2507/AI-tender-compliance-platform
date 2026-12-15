# PLAN-3 — UI/UX Design System v2, Go/No-Go Brief, Tender Workbench and Pipeline Board — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the 7-tab tender page into a decision tool, and fix every money-path bug. The deliverables are a design system v2, a sticky Decision bar with a Go/No-Go Brief, a split-pane Tender Workbench (pdf.js text layer with list-to-page sync), streamed AI progress, and a drag-and-drop Pipeline Board with a calendar and `.ics` export.

**Architecture:**
- **Phase A (S1)** hardens the existing React kit: tokens, fonts, primitives, focus trap, CSS split, 402 resume, a11y and mobile nav. No new backend is needed.
- **Phase B (S4 + S6)** adds consumers for three backend contracts built by PLAN-1/PLAN-2: `GET /api/tenders/{id}/brief`, `GET /api/tenders/{id}/events` (SSE), and streaming `POST /api/rag/{id}/query`. Its one backend task adds `GET /api/tenders/{tender_id}/documents/{document_id}/file` for pdf.js.
- **Phase C (S7)** rebuilds `/tenders` as a board with accessible DnD, a calendar and browser-side `.ics`.
- **Data rules:**
  - Pure logic lives in `src/lib/*.js` and is unit-tested with Vitest.
  - Components are tested with Testing Library under jsdom.
  - The visual smoke uses Playwright with mocked API routes.

**Tech Stack:**
- Existing: React 19, react-router 7, TanStack Query 5, Vite 8, Vitest 3, oxlint, FastAPI and pytest for the one backend task.
- New dev deps: `jsdom`, `@testing-library/react`, `@testing-library/user-event`, `@testing-library/jest-dom`, `@playwright/test`.
- New deps: `pdfjs-dist`, `@dnd-kit/core`, and the fontsource packages listed in A3.

**Spec:** [`../03-UI-UX-AND-PRODUCT-REPRESENTATION-AUDIT.md`](../03-UI-UX-AND-PRODUCT-REPRESENTATION-AUDIT.md). Executors read §1.3 (wireframes), §2 (per-screen specs) and §4 (design system) of that doc.

## Global Constraints

- **Never run `git stash`, `git reset` or `git checkout`.** The working tree carries large uncommitted and staged work. Change files only with edits and inspect with `git status` / `git diff`.
- **Verify gate before each commit that touches the area, and before calling a phase done:**
  - `backend/.venv/bin/pytest backend/tests/ -q` (only when a backend file changed; needs the local Postgres from `backend/.env`, about 2 min)
  - `npm test`
  - `npm run lint`
  - `npm run build`
- **Schema rule:** PLAN-3 adds no migrations. Any column needed here (for example `bid_stage='shortlisted'`) is owned by PLAN-2 and must not be added here.
- **Business rules (`docs/ROADMAP_STATUS.md:5-16`):**
  - Paid results are never shown before payment, so the UI renders the locked state whenever the server returns `verdict: null`.
  - Re-runs are free.
  - Failed stages are refunded automatically.
  - The first tender read each IST day is free.
- **Pricing copy uses server values only** (`/api/plans`, `/api/plans/credits` `costs`). No hardcoded 15/25/60/1 in new code; the fallback stays only in `src/data/tender.js:14`.
- **Pricing v2 values for copy and fixtures:** ₹249 = 100 credits, ₹1,199 = 600, ₹2,999 = 1,800, ₹6,999 = 5,000. A full tender = 100 credits. The first 20 questions per paid tender are free (`pricing.question_free_per_tender`).
- **Welcome copy is exactly:** "Free account = 1 eligibility check + 1 free read a day". The 25 welcome credits are granted after email verification.
- **"credits" is never abbreviated** to "cr" or "Cr" in any UI string.
- **Only verified or relocated citations render page links** (CLAUDE.md). Unverified ones show the quote with the "not found word-for-word" chip and no page.
- **MSE EMD exemption is never asserted by the UI.** It shows the server's `emd_exemption.status` with its clause citation. Similar-work thresholds display the NIT's values, and server defaults carry `assumed: true`, rendered as "assumed".
- **Tokens and copy:**
  - Colors and tokens come only from `src/ui/tokens.css`.
  - No new hex values outside `tokens.css`.
  - No new `style={{` except dynamic sizes.
- **Accessibility floor:**
  - WCAG 2.1 AA contrast;
  - touch targets ≥ 40 px;
  - visible focus;
  - `prefers-reduced-motion` respected.
- **Breakpoints:** `767` / `1023` / `1279` px, and nothing else.
- **Endpoint names are fixed:**
  - `GET /api/tenders/{id}/brief`
  - `GET /api/tenders/{id}/events`
  - `POST /api/rag/{id}/query` with `Accept: text/event-stream`
  - `GET /api/tenders/{tender_id}/documents/{document_id}/file`
  - `GET /api/tenders/{id}/sections`
  - `POST /api/discovery/{irn}/shortlist`
  - `GET /api/config/flags`
- **Feature flag `flags.workbench_ui`** (runtime_config, PLAN-5) gates the Workbench route. With it off, the old tabs render.

## Review Focus

1. **Paid verdict leaks before payment.** The Brief or Decision bar renders a verdict, score or met/not-met while `brief.verdict === null`. Expected: a locked plate and category counts only. Test: B2 `renders locked plate and no score when verdict is null`.
2. **An unverified citation becomes a page jump** in the Checklist, Ask or Brief risks. Expected: no `Open page` button and no PDF navigation. Tests: B9 `unverified items have no page`, B12 `drops unverified citations`.
3. **A 250-page, 40 MB NIT in pdf.js** freezes the tab. Expected: only visible pages ±2 render a canvas and text layer. Test: B7 `renders at most visible±2 pages`.
4. **The SSE stream drops mid-read** (proxy idle timeout, deploy). Expected: reconnect with `Last-Event-ID` up to 3 times, then fall back to 4 s polling with no error toast. Test: B11 `falls back to polling after 3 failed reconnects`.
5. **Devanagari or typographic quotes in a snippet** fail to highlight because client normalisation differs from `backend/app/services/citations.py:36-42`. Expected: the same NFKC, quote/dash fold, hyphenation join and whitespace collapse. Test: B7 `normalize matches backend rules for Devanagari and curly quotes`.

---

## Phase A — S1: tokens v2, fonts, primitives, P1 bugs, a11y, mobile nav

### Task A1: Component test infrastructure

**Files:**
- Modify: `package.json` (devDependencies, scripts)
- Modify: `vite.config.js` (add `test` block)
- Create: `src/test/setup.js`
- Test: `src/test/smoke.test.jsx`

**Interfaces:**
- Produces: jsdom environment for `*.test.jsx`, `@testing-library/jest-dom` matchers, and `renderWithProviders(ui, { route='/', queryClient })` exported from `src/test/render.jsx`. It wraps `QueryClientProvider`, `MemoryRouter` and `ToastProvider`.

- [ ] **Step 1: Install dev deps**

  Run:
  ```
  npm i -D jsdom @testing-library/react @testing-library/user-event @testing-library/jest-dom
  ```

  Expected: `package.json` lists all four packages.
- [ ] **Step 2: Write the failing test** `src/test/smoke.test.jsx`

  ```jsx
  import { screen } from '@testing-library/react';
  import { renderWithProviders } from './render';
  it('renders inside providers', () => {
    renderWithProviders(<p>hello</p>);
    expect(screen.getByText('hello')).toBeInTheDocument();
  });
  ```

- [ ] **Step 3: Run it to verify it fails**

  Run: `npx vitest run src/test/smoke.test.jsx`
  Expected: FAIL, "Cannot find module './render'".
- [ ] **Step 4: Implement the test setup**
  - In `vite.config.js` add `test: { environment: 'node', environmentMatchGlobs: [['src/**/*.test.jsx', 'jsdom']], setupFiles: ['src/test/setup.js'] }`.
  - `setup.js` imports `@testing-library/jest-dom/vitest`.
  - Create `src/test/render.jsx`.
- [ ] **Step 5: Run the tests to verify they pass**

  Run: `npm test`
  Expected: all existing 22+ tests pass, plus 1 new.
- [ ] **Step 6: Commit**

  ```bash
  git add package.json package-lock.json vite.config.js src/test
  git commit -m "test(ui): add jsdom + Testing Library harness"
  ```

### Task A2: Tokens v2 with an AA contrast guard

**Files:**
- Create: `src/lib/contrast.js`
- Modify: `src/ui/tokens.css` (values and new tokens per 03 §4.2–4.7)
- Modify the hardcoded `#fff` sites to `var(--on-status)`:
  - `src/screens/tender/tender.css:141,187`
  - `src/screens/screens.css:47,138`
  - `src/app/shell.css:169`
  - `src/ui/ui.css:626,627,676,680`
- Test: `src/lib/contrast.test.js`, `src/ui/tokens.test.js`

**Interfaces:**
- Produces:
  - `contrastRatio(hexA: string, hexB: string): number` (WCAG 2.1, rounded to 2 dp)
  - `readTokens(cssText: string, theme: 'light'|'dark'): Record<string,string>`, which parses `:root` and `[data-theme="dark"]` blocks.

- [ ] **Step 1: Write the failing tests**

  ```js
  // contrast.test.js
  it('computes known ratios', () => {
    expect(contrastRatio('#000000', '#FFFFFF')).toBe(21);
    expect(contrastRatio('#5B6680', '#FFFFFF')).toBeGreaterThanOrEqual(5.7);
  });
  // tokens.test.js  (reads src/ui/tokens.css with fs)
  const PAIRS = [['--ink','--paper'],['--ink-2','--canvas'],['--ink-3','--paper'],['--ink-3','--canvas'],
    ['--navy','--paper'],['--saffron-ink','--saffron-wash'],['--pass','--pass-wash'],['--fail','--fail-wash'],
    ['--warn','--warn-wash'],['--signal','--signal-wash']];
  it.each(PAIRS)('light %s on %s passes AA', (fg, bg) => expect(contrastRatio(T.light[fg], T.light[bg])).toBeGreaterThanOrEqual(4.5));
  it('dark on-status on pass passes AA', () => expect(contrastRatio(T.dark['--on-status'], T.dark['--pass'])).toBeGreaterThanOrEqual(4.5));
  it('no raw #fff in status CSS', () => { for (const f of STATUS_CSS_FILES) expect(read(f)).not.toMatch(/#fff\b/i); });
  ```

- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/lib/contrast.test.js src/ui/tokens.test.js`
  Expected: FAIL. `--ink-3` gives 4.37, and `--signal` is undefined.
- [ ] **Step 3: Implement `contrastRatio` and `readTokens`. Edit `tokens.css` to the exact v2 table.**
  - Colors: `--ink-3 #5B6680`, `--paper-sunk`, `--saffron-ink`, `--signal`, `--signal-wash`, `--mark`, `--on-status`.
  - Elevation and radius: `--e1`, `--e2`, `--r-xs`, `--r-lg`.
  - Gradients: `--grad-*`.
  - Motion: `--dur-1..5`, `--ease-out`, `--ease-inout`, `--ease-press`.
  - Layout: `--tabbar-h`, `--decisionbar-h`, `--pane-min`, `--z-*`.
  - Keep `--ease` as an alias of `--ease-out`.
- [ ] **Step 4: Run the tests to verify they pass**

  Run: `npx vitest run src/lib/contrast.test.js src/ui/tokens.test.js`
  Expected: PASS.
- [ ] **Step 5: Run `npm run build` and check the result manually.** Today, Tender and Billing must render in light and dark (`npm run dev`) with no visual regressions beyond the intended `--ink-3` darkening.
- [ ] **Step 6: Commit**

  ```bash
  git commit -am "feat(ui): tokens v2 with AA contrast guard"
  ```

### Task A3: Self-hosted fonts (Anek Latin/Devanagari, IBM Plex Sans/Devanagari/Mono)

**Files:**
- Modify: `package.json`
- Modify: `src/main.jsx` (font imports)
- Modify: `index.html:30` (remove Google Fonts links; add one `<link rel="preload">` for Plex Sans 400 latin)
- Modify: `src/ui/tokens.css` (`--font-display`, `--font-ui`, `--font-num`)
- Modify: `src/ui/ui.css:78-81` (`.money`/`.num` use `--font-num`)
- Test: `src/ui/fonts.test.js`

**Interfaces:**
- Produces: `--font-num`, applied by `.money` and `.num`. `<Money>` renders `class="money"`.

- [ ] **Step 1: Verify the package names**

  Run:
  ```
  for p in @fontsource-variable/anek-latin @fontsource-variable/anek-devanagari @fontsource/ibm-plex-sans @fontsource/ibm-plex-sans-devanagari @fontsource/ibm-plex-mono; do npm view $p version || echo MISSING $p; done
  ```

  Expected: five versions printed. For any `MISSING`, use the Google Fonts CSS2 URL for that family in `index.html` instead, and record it in the commit message.
- [ ] **Step 2: Write the failing test**

  ```js
  it('loads no Google Fonts and imports Plex Mono + Devanagari', () => {
    expect(read('index.html')).not.toMatch(/fonts\.googleapis\.com/);
    const main = read('src/main.jsx');
    expect(main).toMatch(/@fontsource\/ibm-plex-mono/);
    expect(main).toMatch(/ibm-plex-sans-devanagari/);
    expect(main).toMatch(/anek-devanagari/);
  });
  it('money class uses the numeric font', () => expect(read('src/ui/ui.css')).toMatch(/\.money[^}]*var\(--font-num\)/s));
  ```

- [ ] **Step 3: Run it to verify it fails**

  Run: `npx vitest run src/ui/fonts.test.js`
  Expected: FAIL.
- [ ] **Step 4: Install the packages and import them**
  - Plex Sans: weights 400/500/600 only.
  - Plex Sans Devanagari: 400 and 600.
  - Plex Mono: 400 and 500.
  - Both Anek families: the variable `wdth.css` entry.
  - Update the font tokens.
- [ ] **Step 5: Run the test and the build**

  Run: `npx vitest run src/ui/fonts.test.js && npm run build`
  Expected: PASS. The build's CSS shows `@font-face` entries with `unicode-range` for Devanagari.
- [ ] **Step 6: Commit**

  ```bash
  git commit -am "feat(ui): self-host Anek + IBM Plex incl. Devanagari and Mono"
  ```

### Task A4: "credits" copy rule and welcome-credit copy

**Files:**
- Modify: `src/lib/costState.js:17,25,28`
- Modify: `src/ui/index.jsx:48-53` (Button `cost` text)
- Modify: `src/screens/public/Landing.jsx:73,162,169,296`
- Modify: `src/screens/public/SignIn.jsx:312-314`
- Modify: `src/screens/public/Try.jsx:135`
- Modify: `src/screens/public/Pricing.jsx:10-15` (use `/api/plans/credits` costs)
- Test: `src/lib/costState.test.js` (update), `src/lib/copy.test.js`

**Interfaces:**
- Produces: `costText(state)` returns exactly:
  - `'25 credits, refunded if it fails'`
  - `'Paid 25 credits, re-run free'`
  - `'Unlock for 25 credits'`
  - `'Daily free read'`
- Produces: `WELCOME_COPY = 'Free account = 1 eligibility check + 1 free read a day'`, exported from `src/lib/site.js`.

- [ ] **Step 1: Write the failing tests**
  - Update the expectations in `costState.test.js` to the strings above.
  - `copy.test.js` greps `src/**/*.{js,jsx}` (excluding `legacy/`) for `/\b\d+\s?cr\b(?!ore)/i` and expects 0 matches.
  - It also expects `Landing.jsx` and `SignIn.jsx` to contain `WELCOME_COPY`, and `Landing.jsx` not to contain "before you spend a rupee".
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/lib/costState.test.js src/lib/copy.test.js`
  Expected: FAIL.
- [ ] **Step 3: Implement the copy changes.**
  - Landing H1: "Know in 2 minutes if a tender is worth bidding."
  - Step 1: "Upload the NIT. Your first read each day is free."
  - CTA: "Read a tender free".
- [ ] **Step 4: Run the tests and lint**

  Run: `npx vitest run src/lib && npm run lint`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "fix(ui): spell out credits; show welcome offer"
  ```

### Task A5: Fix the dialog focus-trap re-run (Add tender closes on space)

**Files:**
- Modify: `src/ui/index.jsx:251-284` (`useOverlay`)
- Modify: `src/app/AppShell.jsx:210-213` (`useCallback` for `close`, belt and braces)
- Test: `src/ui/overlay.test.jsx`

**Interfaces:**
- Produces: `useOverlay(open: boolean, onClose: () => void, ref)`. It stores `onClose` in a ref, and the trap effect depends on `[open]` only.

- [ ] **Step 1: Write the failing test**

  ```jsx
  it('keeps focus in the input while typing when onClose identity changes', async () => {
    function Harness() { const [v, setV] = useState(''); return (
      <Dialog open title="Add tender" onClose={() => {}}><input aria-label="Tender name" value={v} onChange={(e) => setV(e.target.value)} /></Dialog>); }
    renderWithProviders(<Harness />);
    const input = screen.getByLabelText('Tender name');
    await userEvent.click(input); await userEvent.type(input, 'Road work');
    expect(input).toHaveFocus(); expect(input).toHaveValue('Road work');
    expect(screen.getByRole('dialog')).toBeInTheDocument();
  });
  it('still closes on Escape', async () => { /* onClose spy called once */ });
  ```

- [ ] **Step 2: Run it to verify it fails**

  Run: `npx vitest run src/ui/overlay.test.jsx`
  Expected: FAIL. Focus moves to the close button and the value is `'Road'`.
- [ ] **Step 3: Implement the `onClose` ref** (`const onCloseRef = useRef(onClose); useEffect(() => { onCloseRef.current = onClose; })`). The trap reads `onCloseRef.current`.
- [ ] **Step 4: Run it to verify it passes**

  Run: `npx vitest run src/ui/overlay.test.jsx`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "fix(ui): focus trap no longer re-runs on onClose identity"
  ```

### Task A6: Fix the TenderPage CSS chunk split

**Files:**
- Modify: move `.stage-select` (`src/screens/screens.css:3`) and `.form-grid` (`:130`) into `src/ui/ui.css`
- Test: `src/ui/globalcss.test.js`

- [ ] **Step 1: Write the failing test.** `ui.css` matches `/\.stage-select\b/` and `/\.form-grid\b/`; `screens.css` matches neither.
- [ ] **Step 2: Run it to verify it fails**

  Run: `npx vitest run src/ui/globalcss.test.js`
  Expected: FAIL.
- [ ] **Step 3: Move both rules verbatim.**
- [ ] **Step 4: Run the test and the build, and check the CSS chunk**

  Run: `npx vitest run src/ui/globalcss.test.js && npm run build && grep -l stage-select dist/assets/index-*.css`
  Expected: PASS, and the entry CSS contains `stage-select`.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "fix(ui): stage-select/form-grid styles load on direct tender links"
  ```

### Task A7: Resume the task after a 402 (Billing `next` + action)

**Files:**
- Create: `src/lib/resume.js`
- Modify: `src/app/AppShell.jsx:310-335` (insufficient-credits dialog)
- Modify: `src/screens/Billing.jsx` (read `next`/`action`; post-payment panel)
- Test: `src/lib/resume.test.js`, `src/screens/billing.resume.test.jsx`

**Interfaces:**
- Produces:
  - `buildResumeUrl(pathname: string, stage: 'read'|'eligibility'|'bid_file'|'question'): string` returns `'/billing?next=' + encodeURIComponent(pathname) + '&action=' + stage`.
  - `parseResume(search: string): { next: string, action: string } | null`. It returns `null` unless `next` starts with `/tenders/` and has no `//`, and `action` is in the 4 stages.

- [ ] **Step 1: Write the failing tests**

  ```js
  it('round-trips a tender path', () => expect(parseResume(new URL('http://x' + buildResumeUrl('/tenders/abc/eligibility','eligibility')).search)).toEqual({ next: '/tenders/abc/eligibility', action: 'eligibility' }));
  it('rejects external next', () => expect(parseResume('?next=https%3A%2F%2Fevil.com&action=eligibility')).toBeNull());
  it('rejects protocol-relative', () => expect(parseResume('?next=%2F%2Fevil.com&action=read')).toBeNull());
  // billing.resume.test.jsx
  it('shows the return panel after a successful payment and does not auto-charge', async () => {
    // route /billing?next=/tenders/t1/eligibility&action=eligibility ; mock pay success
    expect(await screen.findByRole('link', { name: /back to tender/i })).toHaveAttribute('href', '/tenders/t1/eligibility?run=eligibility');
    expect(fetchMock).not.toHaveBeenCalledWith(expect.stringContaining('/api/compliance/'), expect.anything());
  });
  ```

- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/lib/resume.test.js src/screens/billing.resume.test.jsx`
  Expected: FAIL.
- [ ] **Step 3: Implement.**
  - The dialog button navigates to `buildResumeUrl(location.pathname, detail.stage)`.
  - Map the internal stage key with `{stage2_eligibility:'eligibility', stage3_compile:'bid_file', stage1_screening:'read', rag_query:'question'}`. Both 402 shapes exist (`backend/app/services/credits.py:114-125, 372-381`).
  - Billing shows a Notice: "You need {cost} credits to {action label}".
  - After payment, show the link `next + '?run=' + action`.
  - The tender page shows a confirm button for `?run=`. It never auto-charges.
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/lib/resume.test.js src/screens/billing.resume.test.jsx`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "feat(billing): resume the blocked action after buying credits"
  ```

### Task A8: Form and data primitives

**Files:**
- Modify: `src/ui/index.jsx` (add `Input`, `Select`, `Textarea`, `Checkbox`, `Table`, `Progress`, `Money` fix)
- Modify: `src/ui/ui.css`
- Test: `src/ui/primitives.test.jsx`

**Interfaces:**
- Produces:
  - `Input({ label, hint, error, ...rest })`
  - `Select({ label, options:[{value,label}], ...rest })`
  - `Textarea`
  - `Checkbox({ label, checked, onChange })`. All four wrap `Field`, and the label stays visible.
  - `Table({ columns:[{key, header, numeric?, sortable?, render?}], rows, density='comfortable'|'compact', sort, onSort, stickyHeader=true, caption })`
  - `Progress({ value?: number, max=100, label })`. It is indeterminate when `value` is undefined.
  - `Money({ inr, short=false })`. `short` renders `₹4.85 Cr` / `₹48.5 L` via `formatINRShort`.

- [ ] **Step 1: Write the failing tests**
  - `Select keeps its visible label after a value is chosen`
  - `Table right-aligns numeric columns (cell has class num and text-align end)`
  - `Table header buttons set aria-sort`
  - `Progress exposes aria-valuenow when determinate and omits it when indeterminate`
  - `Money short renders ₹4.85 Cr for 48500000`
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/ui/primitives.test.jsx`
  Expected: FAIL.
- [ ] **Step 3: Implement.** `.num` gets `text-align: end`. `Table` wraps in `.table-wrap` with `overflow-x:auto`; menus inside rows must portal (see A12).
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/ui/primitives.test.jsx`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "feat(ui): Input/Select/Textarea/Checkbox/Table/Progress primitives"
  ```

### Task A9: Accessibility and touch targets

**Files:**
- Modify: `src/screens/tender/TenderPage.jsx:69,130-136` (use `TabList`)
- Modify: `src/app/AppShell.jsx:148-150` (`menuitemradio`)
- Modify: `src/ui/index.jsx:367` (MenuItem `role` prop)
- Modify: `src/ui/ui.css:140,170-177`, `src/screens/tender/tender.css:61-74`
- Modify: `src/screens/tender/EligibilityTab.jsx:123-125,181`
- Modify: `src/app/Notifications.jsx:26,42`
- Test: `src/ui/a11y.test.jsx`

- [ ] **Step 1: Write the failing tests**
  - `tender tabs expose role=tab inside a tablist and arrow keys move selection`
  - `theme menu items are menuitemradio with aria-checked`
  - `eligibility expand button has aria-controls pointing to an existing id`
  - `notifications bell stays visible and shows a retry on API error`
  - `.icon-btn min-height is 40px` (parsed from `ui.css`)
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/ui/a11y.test.jsx`
  Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `.icon-btn` becomes 40 px.
  - `.btn-sm` and `.page-chip` get `position:relative` with `::after{content:'';position:absolute;inset:-6px}` for a 40 px hit area.
  - The bell popover becomes `role="region"` with `aria-label="Alerts"`.
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/ui/a11y.test.jsx`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "fix(a11y): tab semantics, radio menu items, 40px targets, bell error state"
  ```

### Task A10: Mobile navigation and bottom-bar offsets

**Files:**
- Modify: `src/app/AppShell.jsx:48-57` (MOBILE_NAV: Today, Find, Pipeline, Company, More; the More `Sheet` holds EMD and guarantees, Billing, Settings, Admin when `role in ('admin','superadmin')`, and Sign out)
- Modify: `src/ui/ui.css:601-605,742-743`, `src/app/shell.css:128-147`, `src/screens/tender/tender.css:137,155-157`
- Test: `src/app/mobileNav.test.jsx`, `src/ui/mobilecss.test.js`

- [ ] **Step 1: Write the failing tests**
  - `More sheet lists EMD and guarantees, Billing, Settings and Sign out`
  - `admin link appears in More for superadmin`
  - CSS: under `@media (max-width: 1023px)`, `.page` has `padding-bottom: calc(var(--tabbar-h) + var(--s-4))`, `.toast-stack` has `bottom: calc(var(--tabbar-h) + 16px)` and `.ask-bar` has `bottom: var(--tabbar-h)`.
  - CSS: eligibility "Required" and "You have" are not `display:none` under 767 px.
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/app/mobileNav.test.jsx src/ui/mobilecss.test.js`
  Expected: FAIL.
- [ ] **Step 3: Implement.** On phones the eligibility row shows Required and You have as a two-line wrap.
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/app/mobileNav.test.jsx src/ui/mobilecss.test.js`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "fix(mobile): 5-tab nav with More sheet; tab-bar offsets"
  ```

### Task A11: Remove one-click paid actions from lists; cache-safe sign-out; single logo; System theme default

**Files:**
- Modify: `src/screens/Today.jsx:150`, `src/screens/Tenders.jsx:135-137,174` (replace `NextActionButton` with an "Open" link to the tender)
- Modify: `src/app/AppShell.jsx:37-38,97-100` (`queryClient.clear()` on sign-out; inline SVG logo)
- Modify: `src/context/ThemeContext.jsx:8` (default `'system'`)
- Test: `src/app/shell.test.jsx`

- [ ] **Step 1: Write the failing tests**
  - `Today rows contain no button with a credits cost`
  - `shell sign-out clears the query cache`
  - `logo renders one svg and no img`
  - `theme defaults to system`
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/app/shell.test.jsx`
  Expected: FAIL.
- [ ] **Step 3: Implement.** The logo SVG is created from `public/bidbharo-logo-light.png` vector source if one exists. Otherwise keep one `<img>` with a CSS `filter` for dark mode, and record the choice in the commit.
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/app/shell.test.jsx`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "fix(ui): no paid buttons in lists; clear cache on sign-out; system theme"
  ```

### Task A12: Trust fixes: verified-only pages everywhere; honest "Verified" tag; portal menus

**Files:**
- Modify: `src/screens/tender/OverviewTab.jsx:63-68`, `src/screens/tender/AskTab.jsx:48-51,80`, `src/screens/public/Try.jsx:113` (use `CitationChip`)
- Modify: `src/screens/tender/EligibilityTab.jsx:94`, `src/screens/shared/TenderBits.jsx:15`
- Modify: `src/ui/index.jsx` `Menu` (render the list in a portal)
- Test: `src/lib/citations.test.js`, `src/screens/tender/trust.test.jsx`

**Interfaces:**
- Produces: `coverageLabel(rows): string`, which returns `'38 of 42 rules verified against the NIT text'` in `src/lib/citations.js`.

- [ ] **Step 1: Write the failing tests**
  - `coverageLabel counts verified+relocated only`
  - `Overview risk with unverified citation shows no page button`
  - `Menu list is rendered into document.body`
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/lib/citations.test.js src/screens/tender/trust.test.jsx`
  Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/lib/citations.test.js src/screens/tender/trust.test.jsx`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "fix(trust): verified-only page links; honest coverage tag"
  ```

### Task A13: Company onboarding friction

**Files:**
- Modify: `src/screens/company/Documents.jsx:129-170` (multi-file input + drop zone, per-file queue)
- Modify: `src/data/company.js` (`refetchInterval: (q) => q.state.data?.some(d => ['queued','processing'].includes(d.analysis_status)) ? 2000 : false`)
- Modify: `src/screens/Company.jsx:101` (keep section forms mounted, or lift dirty state, plus a confirm on switch)
- Test: `src/screens/company/documents.test.jsx`

- [ ] **Step 1: Write the failing tests**
  - `uploads 3 selected files sequentially and shows each status`
  - `polls while any document is processing and stops after`
  - `switching section with unsaved edits asks to confirm`
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/screens/company/documents.test.jsx`
  Expected: FAIL.
- [ ] **Step 3: Implement.** Respect the server `429 daily_limit` with the message "30 free document reads today are used. Next reads tomorrow."
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/screens/company/documents.test.jsx`
  Expected: PASS.
- [ ] **Step 5: Run the Phase A gate**

  Run: `npm test && npm run lint && npm run build`
  Expected: all pass.
- [ ] **Step 6: Commit**

  ```bash
  git commit -am "feat(company): bulk upload, analysis polling, unsaved-edit guard"
  ```

---

## Phase B1 — S4: Decision bar, Go/No-Go Brief, readiness gate, paywall teaser

### Task B1: Brief data hook

**Files:**
- Modify: `src/services/api.js` (`getBrief(tenderId)`)
- Modify: `src/data/hooks.js` (`qk.brief(id)`, `useBrief(id)`; invalidate on `invalidateBilling` and after eligibility/compile mutations)
- Test: `src/data/brief.test.js`

**Interfaces:**
- Consumes: `GET /api/tenders/{id}/brief` (built in PLAN-2, S4). Response:

  ```json
  {
    "tender_id": "uuid",
    "stage_state": {"read": "paid|locked|free_today", "eligibility": "paid|locked", "bid_file": "paid|locked"},
    "verdict": null | {"key": "ELIGIBLE|LIKELY_ELIGIBLE|NOT_ELIGIBLE|NEEDS_REVIEW", "score": 78, "checked_at": "ISO"},
    "closing_at": "ISO|null", "prebid_meeting_at": "ISO|null", "prebid_query_deadline": "ISO|null",
    "value_inr": 48500000, "bid_capacity_inr": 91000000 | null, "headroom_inr": 42500000 | null,
    "emd_inr": 250000, "emd_exemption": {"status": "granted|denied|not_stated|not_applicable", "citation": Citation|null},
    "tender_fee_inr": 1180, "performance_security_pct": 3.0 | null,
    "rules_found": {"total": 14, "by_category": {"financial": 4, "experience": 5, "documents": 5}},
    "blockers": [{"title": "...", "detail": "...", "citation": Citation|null, "fix_link": "/company/works"}],
    "risks": [{"title": "...", "citation": Citation|null}],
    "corrigenda": [{"field": "closing_at", "was": "...", "now": "...", "citation": Citation|null}],
    "next_action": {"key": "read|eligibility|fix_blockers|bid_file|submit", "label": "...", "cost_credits": 25 | 0},
    "readiness": {"profile_pct": 72, "missing": ["turnover", "works"]}
  }
  ```

  `Citation = {page, clause_ref, snippet, citation_status, assumed?: bool}`. `verdict` and `blockers` are `null`/`[]` until eligibility is paid (server-enforced).
- Produces: `useBrief(id)` returns a TanStack query, with `staleTime` 30 s and `refetchOnWindowFocus: true`.

- [ ] **Step 1: Write the failing tests:** `getBrief calls /api/tenders/t1/brief with bearer`, `useBrief is invalidated after useRunEligibility succeeds`.
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/data/brief.test.js`
  Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/data/brief.test.js`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "feat(data): useBrief for GET /api/tenders/{id}/brief"
  ```

### Task B2: `DecisionBar` (sticky) and `nextAction` fix

**Files:**
- Create: `src/screens/tender/DecisionBar.jsx`
- Modify: `src/screens/tender/tender.css` (sticky, `--e2`, glass on scroll with `@supports` fallback)
- Modify: `src/data/tender.js:72-74` (`nextAction` never offers bid file when the verdict is NOT_ELIGIBLE)
- Modify: `src/screens/tender/TenderPage.jsx:86-128` (replace header facts and StageRail with `DecisionBar`)
- Modify: `src/screens/tender/StageRail.jsx` (3 dots, no "Estimate")
- Test: `src/screens/tender/decisionBar.test.jsx`, `src/data/tender.test.js`

**Interfaces:**
- Consumes: `useBrief(id)` from B1.
- Produces: `DecisionBar({ brief, onAction })`. `onAction(key)` is routed by TenderPage.

- [ ] **Step 1: Write the failing tests**

  ```jsx
  it('renders locked plate and no score when verdict is null', () => {
    render(<DecisionBar brief={{ ...B, verdict: null }} />);
    expect(screen.getByText(/not checked yet/i)).toBeInTheDocument();
    expect(screen.queryByText(/score/i)).toBeNull();
    expect(screen.getByRole('button', { name: /check eligibility, 25 credits/i })).toBeInTheDocument();
  });
  it('shows EMD exemption only with a citation', () => { /* status granted + citation -> "exempt" + chip; not_stated -> "NIT silent: confirm with the department" */ });
  it('NOT_ELIGIBLE offers Fix blockers, not bid pack', () => expect(nextAction({ verdict: 'NOT_ELIGIBLE', ... }).key).toBe('fix_blockers'));
  it('stamp animates once per checked_at', () => { /* class bb-stamp-press present on first render, absent on rerender with same checked_at */ });
  ```

- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/screens/tender/decisionBar.test.jsx src/data/tender.test.js`
  Expected: FAIL.
- [ ] **Step 3: Implement** per 03 §1.3 A / §2.10. Use `Countdown` in saffron, `Money`, `VerdictStamp`, and the `Plate` (navy-wash locked).
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/screens/tender/decisionBar.test.jsx src/data/tender.test.js`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "feat(tender): sticky DecisionBar; no bid-pack upsell on NOT_ELIGIBLE"
  ```

### Task B3: `GoNoGoBrief` replaces the Overview

**Files:**
- Create: `src/screens/tender/GoNoGoBrief.jsx`
- Modify: `src/screens/tender/OverviewTab.jsx` (render the Brief, then "Rules found in this NIT" grouped by category with `CitationChip`, no met/not-met)
- Test: `src/screens/tender/brief.test.jsx`

**Interfaces:**
- Consumes: `brief` from B1, and `t.requirements` (`src/data/tender.js:59`).
- Produces: `GoNoGoBrief({ brief, requirements })`.

- [ ] **Step 1: Write the failing tests:**
  - `before payment shows rules teaser with category counts and no verdict`
  - `after payment lists blockers with verified chips`
  - `similar-work blocker labelled "assumed" when citation.assumed is true`
  - `corrigendum line shows was and now`
  - `rules list shows verbatim clause and no status icons`
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/screens/tender/brief.test.jsx`
  Expected: FAIL.
- [ ] **Step 3: Implement** per the 03 §1.3 B wireframe. The card uses `--grad-verdict-<state>` and `--r-md`; money figures use `--t-3xl` Plex Mono.
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/screens/tender/brief.test.jsx`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "feat(tender): Go/No-Go Brief and rules list after read"
  ```

### Task B4: Readiness gate before the first eligibility check

**Files:**
- Create: `src/screens/tender/ReadinessGate.jsx`
- Modify: `src/screens/tender/Paywall.jsx`, `src/screens/shared/TenderBits.jsx:127-163` (open the gate when `brief.readiness.profile_pct < 60`)
- Modify: `src/screens/public/SignIn.jsx:105` (post-signup optional readiness step before the trial tender)
- Test: `src/screens/tender/readiness.test.jsx`

**Interfaces:**
- Consumes: `useVault()`, `useUpdateVault()` (`src/data/hooks.js:172-183`), and `parseMoney` from `src/screens/company/shared.js:63-68`.
- Produces: `ReadinessGate({ open, onDone, onSkip })`. Fields: `turnover_fy` ×3 (accepts "4.85 cr"), `largest_work_inr` + `largest_work_year`, `is_mse` (Udyam micro/small).

- [ ] **Step 1: Write the failing tests:**
  - `opens instead of charging when profile_pct < 60`
  - `saves the three facts then runs eligibility once`
  - `Skip runs eligibility without saving`
  - `parses "4.85 cr" as 48500000`
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/screens/tender/readiness.test.jsx`
  Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/screens/tender/readiness.test.jsx`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "feat(tender): readiness gate before first paid eligibility"
  ```

### Task B5: Paywall teaser and global run state

**Files:**
- Modify: `src/screens/tender/Paywall.jsx:19-33`
- Modify: `src/data/hooks.js:113-157` (`mutationKey: ['run', id, stage]` on eligibility, compile and final check)
- Modify: `src/screens/tender/EligibilityTab.jsx:45`, `src/screens/shared/TenderBits.jsx:127` (read pending via `useMutationState`)
- Test: `src/screens/tender/paywall.test.jsx`

- [ ] **Step 1: Write the failing tests:**
  - `paywall shows "14 rules found: 4 financial, 5 experience, 5 documents"`
  - `paywall says re-checks are free and refunded if it fails`
  - `pending eligibility shows running state after remount`
  - `completion toast fires when run finishes on another screen`
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/screens/tender/paywall.test.jsx`
  Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/screens/tender/paywall.test.jsx`
  Expected: PASS.
- [ ] **Step 5: Run the gate and commit**

  Run: `npm test && npm run lint && npm run build`
  Expected: all pass.

  ```bash
  git commit -am "feat(tender): paywall teaser; run state survives navigation"
  ```

---

## Phase B2 — S6: Tender Workbench, SSE progress, streaming Ask, visual smoke

### Task B6 (backend): Original document file endpoint for pdf.js

**Files:**
- Modify: `backend/app/api/tenders.py` (new route after `:489`)
- Test: `backend/tests/test_tender_document_file.py`

**Interfaces:**
- Produces: `GET /api/tenders/{tender_id}/documents/{document_id}/file`.
  - Requires a bearer token and tenant ownership (same checks as `get_tender_page_image`, `tenders.py:489`).
  - Returns the stored bytes with `Content-Type` from the stored mime (`application/pdf` for PDFs), `Content-Disposition: inline; filename="<name>"` and `Cache-Control: private, max-age=300`.
  - Returns 404 for another tenant's document, and 401 without a token.
  - Requires the `read` stage to be unlocked (`require_stage` from `backend/app/services/credits.py:384-394` with product `read`, or 402 `stage_locked`).

- [ ] **Step 1: Write the failing tests**

  ```python
  async def test_owner_gets_pdf_bytes(client, tender_with_pdf, auth_headers): r = await client.get(url, headers=auth_headers); assert r.status_code == 200 and r.content[:4] == b"%PDF"
  async def test_other_tenant_gets_404(...): assert r.status_code == 404
  async def test_no_token_401(...): assert r.status_code == 401
  ```

- [ ] **Step 2: Run them to verify they fail**

  Run: `backend/.venv/bin/pytest backend/tests/test_tender_document_file.py -q`
  Expected: 3 failed (404 route).
- [ ] **Step 3: Implement**, reading through the existing storage service (`backend/app/services/storage.py`).
- [ ] **Step 4: Run them to verify they pass**

  Run: `backend/.venv/bin/pytest backend/tests/test_tender_document_file.py -q`
  Expected: 3 passed.
- [ ] **Step 5: Commit**

  ```bash
  git add backend/app/api/tenders.py backend/tests/test_tender_document_file.py
  git commit -m "feat(api): stream original tender document for in-app viewer"
  ```

### Task B7: `PdfPane` (pdf.js, text layer, search, zoom, outline, virtualised)

**Files:**
- Create: `src/lib/textMatch.js`
- Create: `src/screens/tender/workbench/PdfPane.jsx`
- Create: `src/screens/tender/workbench/pdf.css`
- Modify: `package.json` (`pdfjs-dist`)
- Test: `src/lib/textMatch.test.js`, `src/screens/tender/workbench/pdfPane.test.jsx`

**Interfaces:**
- Consumes:
  - B6 file endpoint;
  - `GET /api/tenders/{id}/sections` (PLAN-1 S2 `document_sections`): `[{id, title, level, page_start, page_end}]`;
  - PNG fallback `GET /api/tenders/{id}/pages/{n}/image` for pages with no text layer.
- Produces:
  - `normalize(s: string): string`, which mirrors `backend/app/services/citations.py:36-42`: NFKC, fold ‘’“”–— to ASCII, join `-\n`, collapse whitespace, lowercase.
  - `findSnippetRange(items: {str:string}[], snippet: string): {start:{item,offset}, end:{item,offset}} | null`
  - `PdfPane({ tenderId, documentId, page, highlight?: {page, snippet}, onPageChange })` with imperative `ref.goTo(page, snippet?)`.

- [ ] **Step 1: Write the failing tests**

  ```js
  it('normalize matches backend rules for Devanagari and curly quotes', () => {
    expect(normalize('“Bid  Security” – ₹2,50,000')).toBe('"bid security" - ₹2,50,000');
    expect(normalize('अनुबंध  की\nशर्तें')).toBe('अनुबंध की शर्तें');
    expect(normalize('docu-\nment')).toBe('document');
  });
  it('finds a snippet spanning two text items', () => expect(findSnippetRange([{str:'Average annual'},{str:' turnover of'}], 'annual turnover')).not.toBeNull());
  it('renders at most visible±2 pages', () => { /* mock pdfjs with 250 pages; assert canvas count <= 5 */ });
  ```

- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/lib/textMatch.test.js src/screens/tender/workbench/pdfPane.test.jsx`
  Expected: FAIL.
- [ ] **Step 3: Implement.**
  - Load `pdfjs-dist` via dynamic `import()` inside `PdfPane` only.
  - Set the worker with `new URL('pdfjs-dist/build/pdf.worker.min.mjs', import.meta.url)`.
  - Fetch the file with the bearer token into an ArrayBuffer (no query-string token).
  - Use an IntersectionObserver for virtualisation.
  - Zoom steps: 75/100/125/150/fit-width.
  - Search uses `normalize` across page text.
  - The highlight applies the `bb-cite-reveal` class to the matched spans.
- [ ] **Step 4: Run the tests and the build**

  Run: `npx vitest run src/lib/textMatch.test.js src/screens/tender/workbench/pdfPane.test.jsx && npm run build`
  Expected: PASS. `pdfjs` appears only in a Workbench chunk (check with `grep -l pdfjs dist/assets/*.js` and confirm the entry chunk is not listed).
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "feat(workbench): pdf.js pane with text layer, search, virtualisation"
  ```

### Task B8: `SplitPane`, `Segmented`, and the Workbench route

**Files:**
- Modify: `src/ui/index.jsx` (`SplitPane`, `Segmented`)
- Create: `src/screens/tender/workbench/TenderWorkbench.jsx`, `Inspector.jsx`
- Modify: `src/App.jsx:145-146` (route `/tenders/:id/:mode?` with modes `checklist|boq|bid-pack|ask`; redirects `overview→checklist`, `eligibility→checklist?filter=eligibility`, `documents→checklist?filter=documents`, `changes→checklist?filter=changed`, `bid-file→bid-pack`)
- Modify: `src/services/api.js`, `src/data/hooks.js` (`useFlags()` reading `GET /api/config/flags`, query key `['config','flags']`)
- Test: `src/ui/splitPane.test.jsx`, `src/screens/tender/workbench/route.test.jsx`

**Interfaces:**
- Consumes: `GET /api/config/flags` (PLAN-5 Task B3, no auth) returns `{"flags": {"workbench_ui": boolean, ...}}`; costs and free caps come from `GET /api/config/public`.
- Produces:
  - `SplitPane({ left, right, defaultRatio=0.56, min=420, storageKey })`, with `role="separator"`, `aria-valuenow` and ArrowLeft/Right 2% steps.
  - `Segmented({ options, value, onChange })`, with radiogroup semantics.

- [ ] **Step 1: Write the failing tests:**
  - `separator resizes with arrow keys and clamps to min`
  - `old /tenders/t1/eligibility redirects to /tenders/t1/checklist?filter=eligibility when flag on`
  - `flag off keeps old tabs`
  - `below 1024px renders Segmented Checklist|Document`
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/ui/splitPane.test.jsx src/screens/tender/workbench/route.test.jsx`
  Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/ui/splitPane.test.jsx src/screens/tender/workbench/route.test.jsx`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "feat(workbench): split-pane layout, modes, legacy tab redirects behind flag"
  ```

### Task B9: Unified Checklist model and view

**Files:**
- Create: `src/lib/checklist.js`
- Create: `src/screens/tender/workbench/ChecklistPane.jsx`
- Test: `src/lib/checklist.test.js`, `src/screens/tender/workbench/checklist.test.jsx`

**Interfaces:**
- Consumes:
  - tender (`src/data/tender.js` shape);
  - compliance results (`useCompliance`, only when paid);
  - corrigendum changes (`useCorrigenda`);
  - `bid_pack_items` (PLAN-2 S4, when present).
- Produces: `buildChecklist({ tender, compliance, corrigenda, packItems }): Item[]`, where:
  - `Item = { id, kind: 'rule'|'document'|'fact'|'risk'|'change', title, status: 'blocking'|'missing'|'check'|'met'|'na'|'unchecked'|'changed', required?, have?, citation, page: number|null, mandatory: bool }`;
  - `page` is non-null only for `citation_status in ('verified','relocated')`.
- Produces: `countByFilter(items): Record<filter, number>`.

- [ ] **Step 1: Write the failing tests:**
  - `unpaid rules have status unchecked and no have`
  - `unverified items have no page`
  - `corrigendum change marks linked rule changed`
  - `blocking sorts first then mandatory`
  - `counts match filters`
  - view: `j/k move selection; n jumps to next blocking; Mark reviewed persists per user`
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/lib/checklist.test.js src/screens/tender/workbench/checklist.test.jsx`
  Expected: FAIL.
- [ ] **Step 3: Implement.**
  - Reuse the bucket mapping from `src/lib/eligibility.js:3-34`.
  - "Mark reviewed" is stored in `localStorage` key `bb:reviewed:<tenderId>` (a UI preference only).
  - Export CSV via a Blob.
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/lib/checklist.test.js src/screens/tender/workbench/checklist.test.jsx`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "feat(workbench): unified clause-cited checklist"
  ```

### Task B10: List-to-page sync

**Files:**
- Create: `src/screens/tender/workbench/syncReducer.js`
- Modify: `TenderWorkbench.jsx`, `ChecklistPane.jsx`, `PdfPane.jsx`
- Test: `src/screens/tender/workbench/sync.test.js`

**Interfaces:**
- Produces: `syncReducer(state, action)`. Actions:
  - `{type:'select', itemId}` sets `pdfTarget={page, snippet}` when the item has a page;
  - `{type:'pageVisible', page}` sets `flashIds` for items on that page;
  - `{type:'clearFlash'}`.

- [ ] **Step 1: Write the failing tests:**
  - `select verified item targets its page and snippet`
  - `select unverified item leaves pdfTarget unchanged`
  - `pageVisible flashes items cited on that page`
  - `mobile select switches segment to Document and back chip returns`
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/screens/tender/workbench/sync.test.js`
  Expected: FAIL.
- [ ] **Step 3: Implement.** Use `bb-row-flash` (900 ms) and `bb-cite-reveal`.
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/screens/tender/workbench/sync.test.js`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "feat(workbench): list<->page sync with highlight reveal"
  ```

### Task B11: SSE progress (`useTenderEvents` + `StepList`)

**Files:**
- Create: `src/lib/sse.js`
- Modify: `src/data/hooks.js` (`useTenderEvents(id, { enabled })`)
- Modify: `src/ui/index.jsx` (`StepList`)
- Modify: `src/screens/tender/TenderPage.jsx:167-202` (Processing view)
- Modify: `src/services/api.js:563-600` (delete `subscribeTenderStatus`)
- Test: `src/lib/sse.test.js`, `src/data/tenderEvents.test.js`

**Interfaces:**
- Consumes: `GET /api/tenders/{id}/events` (PLAN-1 S2) with `Accept: text/event-stream`, a bearer header and `Last-Event-ID`. Events:
  - `step` `{key, label, status:'running'|'done'|'error', pct?, eta_s?, page?, pages?}`
  - `partial` `{kind:'fact'|'requirement', data}`
  - `done` `{tender_status}`
  - `error` `{code, message, refunded_credits}`
- Produces:
  - `parseSSE(buffer: string): { events: {id?, event, data}[], rest: string }`
  - `useTenderEvents` returns `{ steps, partials, done, error, mode: 'sse'|'poll' }`.

- [ ] **Step 1: Write the failing tests:**
  - `parseSSE splits multi-event chunks and keeps partial tail`
  - `ignores comment heartbeats`
  - `reconnects with Last-Event-ID`
  - `falls back to polling after 3 failed reconnects`
  - `error event shows exact refunded credits`
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/lib/sse.test.js src/data/tenderEvents.test.js`
  Expected: FAIL.
- [ ] **Step 3: Implement.**
  - The fetch-stream reader uses `TextDecoderStream`.
  - Backoff is 1/2/4 s.
  - On `done`, invalidate `qk.tender(id)` and `qk.brief(id)`.
  - Steps animate with `bb-stream-step`, and partial facts fade in.
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/lib/sse.test.js src/data/tenderEvents.test.js`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "feat(tender): streamed read progress via /events with poll fallback"
  ```

### Task B12: Streaming Ask

**Files:**
- Modify: `src/services/api.js` (`askStream(tenderId, question, { signal, onToken, onCitations })`)
- Modify: `src/screens/tender/AskTab.jsx` (becomes the Inspector `ask` mode)
- Create: `src/lib/answer.jsx` (`renderAnswer(text)` returns React nodes: paragraphs, `-`/`1.` lists, `**bold**`, with no HTML injection)
- Test: `src/lib/answer.test.jsx`, `src/screens/tender/ask.test.jsx`

**Interfaces:**
- Consumes: `POST /api/rag/{id}/query` with `Accept: text/event-stream` (PLAN-1). Events:
  - `token` `{t}`
  - `citations` `[{page, clause_ref, snippet, citation_status}]`
  - `done` `{credits_charged, free_left}`
  - `error` `{code, refunded}`
- Produces: Stop via `AbortController`; the cost line from `done.free_left` ("Free: 14 of 20 questions left on this tender").

- [ ] **Step 1: Write the failing tests:**
  - `renderAnswer never renders raw HTML from <script>`
  - `renders bullet list`
  - `tokens append progressively`
  - `Stop aborts the request`
  - `drops unverified citations`
  - `suggestion chip fills input and does not send`
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/lib/answer.test.jsx src/screens/tender/ask.test.jsx`
  Expected: FAIL.
- [ ] **Step 3: Implement.** Citation chips call `syncReducer` `select` to drive the PDF.
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/lib/answer.test.jsx src/screens/tender/ask.test.jsx`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "feat(ask): streaming answers with stop and verified citations"
  ```

### Task B13: Playwright visual smoke

**Files:**
- Modify: `package.json` (dev `@playwright/test`; script `"test:e2e": "playwright test"`)
- Create: `playwright.config.js` (webServer `npm run dev`; projects `desktop-1440` and `mobile-390`; `colorScheme` light/dark)
- Create: `e2e/fixtures/*.json` (tender, brief locked/paid, checklist, plans v2)
- Create: `e2e/smoke.spec.js`, `e2e/__screenshots__/`

**Interfaces:**
- Consumes: all API calls are mocked with `page.route('**/api/**', ...)`. No backend is needed.

- [ ] **Step 1: Write the specs:**
  - `landing shows welcome copy and plans from API`
  - `workbench locked brief has no score`
  - `selecting a verified row highlights PDF text` (pdf fixture `e2e/fixtures/sample.pdf`, 3 pages)
  - `mobile tender shows Segmented and ask bar above tab bar`
  - `dark mode Today matches snapshot`
- [ ] **Step 2: Install browsers and record baselines**

  Run: `npx playwright install chromium && npx playwright test --update-snapshots`
  Expected: baselines written.
- [ ] **Step 3: Run the suite**

  Run: `npm run test:e2e`
  Expected: 5 passed.
- [ ] **Step 4: Run the Phase B gate and commit**

  Run: `npm test && npm run lint && npm run build`
  Expected: all pass.

  ```bash
  git add playwright.config.js e2e package.json package-lock.json
  git commit -m "test(e2e): Playwright visual smoke for workbench and money paths"
  ```

---

## Phase C — S7: Pipeline Board, calendar, `.ics`

### Task C1: Board column model

**Files:**
- Modify: `src/data/tender.js` (`BID_STAGES` adds `{id:'shortlisted', label:'Shortlisted'}`)
- Create: `src/lib/board.js`
- Test: `src/lib/board.test.js`

**Interfaces:**
- Produces:
  - `boardColumn(t): 'shortlisted'|'reading'|'deciding'|'preparing'|'submitted'|'result'`. `reading` applies when `status in ('pending','processing')`, whatever the stage. `deciding` covers `new` and `reviewing`. `result` covers `won`, `lost` and `dropped`.
  - `canDrop(t, to): { ok: boolean, confirm?: string, dialog?: 'outcome' }`:
    - `reading` is never droppable;
    - `result` returns `dialog:'outcome'`;
    - `preparing` with verdict NOT_ELIGIBLE returns `confirm`.
  - `columnToStage(to, current): string`.

- [ ] **Step 1: Write the failing tests:** `processing tender is in reading`, `new and reviewing are deciding`, `cannot drop into reading`, `drop into result asks outcome`, `preparing on NOT_ELIGIBLE asks confirm`.
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/lib/board.test.js`
  Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/lib/board.test.js`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "feat(pipeline): board column and drop rules"
  ```

### Task C2: Drag-and-drop Board (keyboard accessible)

**Files:**
- Modify: `package.json` (`@dnd-kit/core`)
- Modify: `src/screens/Tenders.jsx:110-145` (columns from `boardColumn`; card shows authority, value, EMD, days left, verdict or estimate pill, processing progress)
- Test: `src/screens/pipeline.test.jsx`

**Interfaces:**
- Consumes: `useUpdateTender()` (optimistic, `src/data/hooks.js:60-81`) and `OutcomeDialog` (`src/screens/shared/TenderBits.jsx:18-120`).

- [ ] **Step 1: Write the failing tests:**
  - `keyboard: space picks, arrow right moves, space drops and calls update with stage preparing`
  - `drop into Result opens OutcomeDialog`
  - `dragging into Reading is refused with a live-region message`
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/screens/pipeline.test.jsx`
  Expected: FAIL.
- [ ] **Step 3: Implement** with `KeyboardSensor` + `PointerSensor`, announcements via `@dnd-kit/core` accessibility props, and the dragged card at `--e2`.
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/screens/pipeline.test.jsx`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "feat(pipeline): accessible drag-and-drop board"
  ```

### Task C3: Free Shortlist from Find and Today

**Files:**
- Modify: `src/services/api.js` (`shortlistTender(irn)`)
- Modify: `src/data/hooks.js` (`useShortlist`)
- Modify: `src/screens/Find.jsx:238-246`, `src/screens/Today.jsx:196-222`
- Test: `src/screens/find.shortlist.test.jsx`

**Interfaces:**
- Consumes: `POST /api/discovery/{irn}/shortlist` (PLAN-2). It creates a tender with `bid_stage='shortlisted'`, no read and no charge, and returns `{tender_id}`. It is idempotent per tenant and irn.

- [ ] **Step 1: Write the failing tests:** `Shortlist button shows no cost and calls endpoint`, `second click shows "In pipeline" link`, `estimate uses pill not VerdictStamp`.
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/screens/find.shortlist.test.jsx`
  Expected: FAIL.
- [ ] **Step 3: Implement.** Also:
  - complete `STATES` (36 states/UTs + "Central (CPPP)");
  - give filters visible labels;
  - remove the hidden `works` default.
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/screens/find.shortlist.test.jsx`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "feat(find): free shortlist into pipeline; full state list"
  ```

### Task C4: Calendar view

**Files:**
- Create: `src/lib/calendar.js`
- Create: `src/screens/pipeline/CalendarView.jsx`
- Modify: `src/screens/Tenders.jsx` (view `calendar` in the URL)
- Modify: `src/screens/Today.jsx` ("This week" strip uses the same events)
- Test: `src/lib/calendar.test.js`, `src/screens/pipeline/calendar.test.jsx`

**Interfaces:**
- Produces: `buildCalendarEvents({ tenders, instruments }): Event[]`, where:
  - `Event = {id, kind: 'closing'|'prebid'|'query_deadline'|'instrument_expiry', start: ISO, title, tenderId?, instrumentId?}`;
  - all times are IST.

- [ ] **Step 1: Write the failing tests:**
  - `closing and prebid events from tenders`
  - `instrument expiry events`
  - `skips tenders without dates`
  - view: `month grid on desktop`, `agenda list under 768px`
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/lib/calendar.test.js src/screens/pipeline/calendar.test.jsx`
  Expected: FAIL.
- [ ] **Step 3: Implement.** Colours: closing `--saffron`, prebid `--navy`, expiry `--warn`.
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/lib/calendar.test.js src/screens/pipeline/calendar.test.jsx`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "feat(pipeline): deadline calendar and Today week strip"
  ```

### Task C5: `.ics` export (browser-side)

**Files:**
- Create: `src/lib/ics.js`
- Modify: `CalendarView.jsx`, `DecisionBar.jsx` ("Add to calendar")
- Test: `src/lib/ics.test.js`

**Interfaces:**
- Produces: `toICS(events: Event[], { prodId = '-//BidBharo//Pipeline//EN' }): string`. It is RFC 5545:
  - `CRLF` line endings;
  - lines folded at 75 octets;
  - `,` `;` `\` and newlines escaped;
  - `DTSTART`/`DTEND` in UTC with `Z`;
  - stable `UID` `<event.id>@bidbharo.com`;
  - `VALARM` `TRIGGER:-P1D` for closing events.

- [ ] **Step 1: Write the failing tests:**
  - `uses CRLF`
  - `folds long lines at 75 octets`
  - `escapes commas and semicolons`
  - `converts 15:00 IST to 093000Z`
  - `closing has a 1-day alarm`
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/lib/ics.test.js`
  Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/lib/ics.test.js`
  Expected: PASS.
- [ ] **Step 5: Commit**

  ```bash
  git commit -am "feat(pipeline): .ics export for deadlines"
  ```

### Task C6: List view upgrade and bulk actions

**Files:**
- Modify: `src/screens/Tenders.jsx:150-180` (use `Table` from A8; columns Tender, Authority, Value, EMD, Closes, Verdict, Stage; filters "Closing within", stage, portal; cards under 768 px chosen by `matchMedia` listener, not a one-time `innerWidth`)
- Test: `src/screens/pipelineList.test.jsx`

- [ ] **Step 1: Write the failing tests:**
  - `list shows EMD and Verdict columns right-aligned money`
  - `closing-within 7 days filter`
  - `bulk move stage calls update for each selected`
  - `export CSV includes header row`
  - `phone width renders cards`
- [ ] **Step 2: Run them to verify they fail**

  Run: `npx vitest run src/screens/pipelineList.test.jsx`
  Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them to verify they pass**

  Run: `npx vitest run src/screens/pipelineList.test.jsx`
  Expected: PASS.
- [ ] **Step 5: Run the final gate and commit**

  Run: `npm test && npm run lint && npm run build && npm run test:e2e`
  Expected: all pass.

  ```bash
  git commit -am "feat(pipeline): list view columns, filters, bulk actions"
  ```

---

## Contracts this plan adds (must match PLAN-1/2/5)

| Contract | Owner | Sprint |
|---|---|---|
| `GET /api/tenders/{id}/brief` (shape in B1) | PLAN-2 | S4 |
| `GET /api/tenders/{id}/events` (events in B11) | PLAN-1 | S2 |
| `POST /api/rag/{id}/query` + `Accept: text/event-stream` (events in B12; `free_left` from `pricing.question_free_per_tender`) | PLAN-1 / PLAN-2 | S2 / S4 |
| `GET /api/tenders/{id}/sections` | PLAN-1 (`0008_document_index`) | S2 |
| `GET /api/tenders/{tender_id}/documents/{document_id}/file` | **PLAN-3 B6** | S6 |
| `POST /api/discovery/{irn}/shortlist` + `bid_stage='shortlisted'` | PLAN-2 | S7 |
| `GET /api/config/flags` (`flags.workbench_ui`) and `GET /api/config/public` (costs, free caps) | PLAN-5 Task B3 | S1 |
