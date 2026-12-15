# PLAN-6: Landing page redesign and app shell headings

Status: concept for approval. Nothing is implemented yet.
Date: 2026-12-15. Evidence: headless Chrome screenshots of `/` at 1366×768, 1440×900, 390×844 and full page (light theme, local Vite).

## 1. Requests covered

1. Light mode is the default everywhere. The public pages (landing, pricing, sign-in, try, legal) are always light, even if the user chose dark inside the app.
2. In the app, the page heading ("Today", "Find tenders", ...) moves out of the content area into the top bar.
3. The landing hero fits one screen, including a 1366×768 laptop.
4. A deeper landing redesign: better background and components; a hero carousel of tender photos under a dark faded gradient; blue and orange used with restraint.
5. Copy upgrades where they help.

## 2. Audit of the current landing page

Each finding includes the evidence for it.

| # | Finding | Evidence | Severity |
|---|---|---|---|
| L1 | The hero is taller than the screen. At 1366×768 the sample sheet runs about 830 px, so its verdict ("Not eligible") is below the fold, and the fold is where the sheet's point lands. | `land-1366x768.png`; `.pub-hero { padding: var(--s-12) 0 }` plus a sheet with 5 rows | P1 |
| L2 | One flat grey-blue background (`--canvas #eef1f6`) covers every section, and only hairlines separate them. The page has no depth and reads like an admin screen, not a front door. | full-page screenshot | P1 |
| L3 | The brand orange is nearly absent. Saffron appears once ("Closes in 3 days"); the logo's orange appears nowhere else. Navy appears only on buttons. | full-page screenshot | P2 |
| L4 | There are no images and nothing shows the subject: no sites, works or offices. A contractor can't tell in 1 second that this is about their world. | full-page screenshot | P1 |
| L5 | All 5 sections share one layout: heading on the left, content on the right. The rhythm is monotone, so nothing stands out while scrolling. | sections "Where tenders come from" through FAQ | P2 |
| L6 | In "How it works" the credit cost is small grey text at the bottom of each step. Price per step is a selling point and is hidden. | steps 1–5 | P2 |
| L7 | Trust cues (portals read, "not part of any government portal", privacy promises) sit far below the hero. Nothing near the CTA says "your papers are safe". | full-page screenshot | P2 |
| L8 | The final CTA band is thin and has the same weight as the footer above it. The page ends without a closing moment. | bottom of full page | P3 |
| L9 | The fonts are good and stay: Anek Latin display, IBM Plex Sans UI, Plex Mono for clause references. The mono `p. 6 · cl. 4.1` chips are real data and the most distinctive detail on the page. | — | keep |
| L10 | The copy is clear and honest: no invented stats, and an "Illustration, not a live tender" tag. Only small upgrades are needed (§5). | — | keep |

App shell (the screenshot you sent):

| # | Finding | Severity |
|---|---|---|
| S1 | The top bar holds only the "Add tender" button, so the 113 px band at the top is wasted. The page `h1` then repeats below it, so the content starts about 260 px down. | P2 |
| S2 | Theme: `index.html` and `ThemeContext` already default to `light` (verified). But the public pages inherit a stored `dark` choice, because tokens switch on `[data-theme='dark']` set on `<html>`. | P2 |

## 3. Concept: "From site to sheet"

The idea: the hero shows the contractor's world (works sites, drawings, offices) as a photo under a deep navy gradient. On top of it sits the clean white eligibility sheet, the product's output. The page moves from the photo (their problem) to paper (our answer). All the boldness goes into the hero. Every section after it is quiet, light and disciplined.

### Palette (light theme; existing tokens plus 2 new ones)

| Name | Hex | Use |
|---|---|---|
| Navy | `#0e3a8a` (existing `--navy`) | Primary buttons, links, step numbers, focus |
| Night navy | `#071a3d` (new `--navy-night`) | Hero gradient, the documents band, footer |
| Saffron | `#c94a06` (existing `--saffron`) | Hero primary CTA on dark (white text, contrast 4.9:1), credit-cost tags, verdict stamp. At most 1 saffron element per screen. |
| Paper | `#ffffff` | Default section background |
| Mist | `#f4f7fb` (new `--mist`, replaces `--canvas` on public pages) | Alternate section background |
| Blueprint line | `rgba(14,58,138,0.06)` | 24 px grid texture on 2 bands only: how it works and the documents band. It recalls the works drawings these contractors bid on. |

Pass, fail and warn keep their current tokens. Cyan from the logo is not used on the page, to avoid a third accent.

### Type

- **Display:** Anek Latin, using its width axis: hero at `wdth 85, wght 700`, section headings at `wdth 95, wght 650`. The condensed hero headline is the type moment.
- **Body and UI:** IBM Plex Sans 400/500/600. Body line length is capped at 68ch.
- **Data:** Plex Mono only for clause references and credit amounts, which are real data, not decoration.
- **Scale:** keep the existing `--t-*` tokens; hero is `clamp(2.25rem, 1.2rem + 3.4vw, 3.75rem)`, line-height 1.02.
- **Rules:** no all-caps eyebrow labels, no single-word colour accents in headlines, and no arrows added to button text.

### Layout (desktop)

```
┌──────────────────────────── nav (white, 64px) ─────────────────────────────┐
│ HERO  min-height: calc(100svh - 64px), capped at 860px                     │
│ [photo carousel, crossfade 7s] + gradient: night navy 92% → 70% → 30% (L→R)│
│  H1 (white, condensed, 3 lines max)          ┌ white sheet card ────────┐  │
│  lead (white 85%)                            │ tender header            │  │
│  [Read a tender free](saffron) [Sign in](ghost) │ 3 rule rows (tick in) │  │
│  trust line: CPPP · GeM · IREPS · NIC states │ verdict stamp            │  │
│  privacy line with lock icon                 └──────────────────────────┘  │
│ bottom 80px of the hero fades into Paper                                   │
├────────────────────────────────────────────────────────────────────────────┤
│ HOW IT WORKS (Mist + blueprint grid)                                       │
│  ①──────②──────③──────④──────⑤   connector line; each step shows its     │
│  title / 1 line / [cost tag in saffron-wash]                               │
├────────────────────────────────────────────────────────────────────────────┤
│ WHAT IT CHECKS (Paper)  3×2 grid, icon + title + 2 lines, no boxed cards   │
├────────────────────────────────────────────────────────────────────────────┤
│ PAY PER TENDER (Mist)  4 stage tiles in a row: big mono credit number,     │
│  name, one line; "First read each day free" + refund note under them       │
├────────────────────────────────────────────────────────────────────────────┤
│ YOUR DOCUMENTS (Night navy + faint blueprint)  3 promises in white,        │
│  sources paragraph and the "not part of any government portal" note        │
├────────────────────────────────────────────────────────────────────────────┤
│ QUESTIONS (Paper)  centred 760px accordion                                 │
├────────────────────────────────────────────────────────────────────────────┤
│ CLOSING CTA  photo band (1 carousel image, the same gradient), H2 + saffron│
│  button                                                                    │
├────────────────────────────────────────────────────────────────────────────┤
│ FOOTER (Night navy, light logo)                                            │
└────────────────────────────────────────────────────────────────────────────┘
```

On mobile (390 px), the hero shows copy only, with the photo behind it at 100svh. The sheet card moves just below the hero, overlapping it by 48 px, so the first screen is headline + CTA + trust line.

Alignment: text is left-aligned throughout. Only the FAQ column and the closing CTA are centred.

### Principles

1. **One loud moment.** The hero photo, gradient and sheet are the memorable part. Below it there are no gradients, glows or card shadows; sections alternate Paper and Mist and are separated by space, not boxes.
2. **Orange means "costs credits" or "act".** Saffron marks only the hero CTA, the credit tags and the verdict stamp. If a screen has two saffron elements, remove one.
3. **Real data is the decoration.** Clause chips, credit numbers and verdicts carry the visual interest. No invented statistics or customer counts.
4. **Motion has one job.** On load, the sheet's 3 rows tick in one after another (Meets, Meets, Falls short), then the verdict stamp lands, about 1.4 s in total. The carousel crossfades slowly. Nothing else animates on its own. `prefers-reduced-motion` gets the static first photo and the finished sheet.

### Self-review against generic defaults (what I changed)

- I first drafted a stat row under the hero ("10,000+ tenders read"). I cut it: there are no real numbers to show, and it is a template trait.
- I first drafted all sections as rounded cards with shadows. I replaced that with bands and space (SaaS-card kit default).
- I first drafted the saffron gradient as a wash behind headings. I cut it: orange is reserved for cost and action.
- I kept the blueprint grid because it comes from the subject (works drawings). I limited it to 2 bands so it doesn't become wallpaper.

## 4. Hero photo carousel

- **Count:** 4 photos at 1920×1080, WebP at most 180 KB each, plus a 960 w variant through `srcset`. Stored in `public/landing/hero-1..4.webp`.
- **Subjects:**
  1. Road or flyover works with workers in hi-vis.
  2. Building construction.
  3. Engineers reviewing drawings on site.
  4. An office desk with tender files and documents.

  None may show identifiable government logos, real people's faces in close-up, or another company's branding.
- **Source:** Unsplash or Pexels. Both licenses allow free commercial use without attribution. The source URL and author of each photo go in `public/landing/CREDITS.md`. If you have your own photos, send them and I'll use those instead.
- **Loading:**
  - Photo 1 is the LCP image: `<img fetchpriority="high">` with a `<link rel=preload>`.
  - Photos 2–4 load after `load`.
  - All photos are `aria-hidden`, use `object-fit: cover`, and have no alt text (they are decorative).
  - Crossfade is 7 s per photo with a 1.2 s fade, and pauses while the tab is hidden.
- **Gradient:** `linear-gradient(90deg, rgb(7 26 61 / .92) 0%, rgb(7 26 61 / .74) 48%, rgb(7 26 61 / .30) 100%)`, plus a bottom fade into Paper over 80 px. White text on the darkest part has more than 10:1 contrast.

## 5. Copy upgrades (content is kept; only these change)

| Where | Now | Proposed |
|---|---|---|
| Hero trust line | (none) | "Reads NITs from CPPP, GeM, IREPS and state NIC portals." |
| Hero privacy line | (far below) | "Your papers stay private to your company." (lock icon) |
| How it works sub | "Five steps from NIT to bid file. You pay only for the steps you use." | Keep |
| Pricing heading | "Pay per tender" | "Pay per tender. No subscription." |
| Sources band | standalone section | merged into the documents band as one paragraph (removes a monotone section) |
| Closing CTA | "Have a NIT open? Check it now." | "Have an NIT open? Check it before you pay the tender fee." |
| Hero microcopy | 3 lines of free-credit detail | "First tender free, no account. 25 welcome credits after you verify your email." |

## 6. Tasks (TDD; no commits until you ask)

### T1: Public pages always light
- **Files:**
  - `src/ui/tokens.css`: light selector becomes `:root, [data-theme='light']`.
  - `src/screens/public/PublicLayout.jsx`: wrapper gets `data-theme="light"` and `style.colorScheme='light'`.
- **Test:** `src/screens/public/PublicLayout.test.jsx`. With `<html data-theme="dark">`, the `.pub` wrapper has `data-theme="light"`.
- **Test:** `ThemeContext` with empty `localStorage` resolves to `light`.

### T2: Page heading in the top bar
- **Files:**
  - `src/app/AppShell.jsx`: add a `PAGE_TITLES` map (`/today` Today, `/find` Find tenders, `/tenders` My tenders, `/company` Company, `/instruments` EMD and guarantees, `/billing` Billing, `/settings` Settings, `/admin` Admin). The top bar renders `<h1 className="topbar-title">`. On `/tenders/:id` it renders "My tenders" as a link, and the tender page keeps its own long title in the content.
  - `src/ui/ui.css` (or the shell CSS): `.topbar-title`, ellipsis on narrow screens.
  - Remove the content `h1` from `Today`, `Find`, `Tenders` (both states), `Company`, `Instruments`, `Billing` and `Settings`. Each `page-head` keeps its subtitle `<p>` and actions.
- **Tests:**
  - `src/app/pageTitle.test.jsx`. At `/find`, `getByRole('banner')` contains heading level 1 "Find tenders", and the page has exactly one `h1`.
  - At `/tenders/123`, the banner has a "My tenders" link.

### T3: Hero photo assets
- Download 4 photos (§4), convert with `cwebp -q 72 -resize 1920 0` plus a 960 w variant, and write `public/landing/CREDITS.md`.
- **Check:** each file is at most 180 KB.

### T4: Hero rebuild that fits one screen
- **Files:**
  - `src/screens/public/Landing.jsx`: hero markup.
  - New `src/screens/public/HeroCarousel.jsx`.
  - `public.css`: hero section.
- **Fit rule:**
  - `min-height: calc(100svh - 64px)`, `max-height: 860px`, content vertically centred.
  - The sheet shows 3 rows + verdict (the other 2 rows move to the Try page, which already shows a full sheet).
  - `@media (max-height: 780px)` tightens hero padding and sheet row padding.
- **Tests:**
  - `HeroCarousel.test.jsx`: only one image has `fetchpriority="high"`; all are `aria-hidden`; with reduced motion there is no interval.
  - Screenshot check at 1366×768, 1280×720, 1440×900 and 390×844: the verdict stamp's bottom edge is within the first viewport on desktop sizes. Done with a headless Chrome script in the scratchpad, not a test dependency.

### T5: Section restyle
- **Files:** `Landing.jsx` and `public.css` for the steps timeline, checks grid with icons, pricing tiles, documents night band (which absorbs the sources section), centred FAQ, closing photo CTA, and night-navy footer (`PublicLayout.jsx`, light logo `bidbharo-logo-dark.webp`).
- **Tokens:** `--navy-night` and `--mist` added in `tokens.css`, light theme only.
- **Test:** `copy.test.js` gets the new lines from §5. Existing Landing and Pricing tests stay green.

### T6: Motion
- Sheet rows tick in on load, using CSS `@keyframes` with `animation-delay` per row, all inside `@media (prefers-reduced-motion: no-preference)`. No JavaScript animation library.

### T7: Verify
- Run `npm test`, `npm run lint` and `npm run build`.
- Take before and after screenshots at 4 sizes.
- Size check: CSS +≤6 kB gzip, no new runtime dependency, LCP image at most 180 KB.
- Keyboard pass: skip link, nav, CTAs, FAQ.

## 7. Out of scope
- The app's own design-system rebuild (PLAN-3 A2/A3/A8–A13).
- The dark theme for public pages (dropped by request).
- New pages (Solutions, Blog) beyond inheriting the new footer and light pinning.
