# 03 — UI/UX and Product Representation Audit

**Date:** 2026-12-15 · **Branch:** `ui-ux-rework` (working tree, uncommitted rebuild) · **Scope:** every route in `src/App.jsx`, `src/app/*`, `src/ui/*`, `src/screens/**`, `src/pages/Admin.jsx`, `src/components/admin/*`, all CSS, `docs/ux/UX_SPEC.md`.
**Method:** full read of the source, a scratch production build (`vite build --outDir <scratchpad>/dist`, no repo `dist/` written), grep counts for inline styles and hex values, WCAG contrast computed from `src/ui/tokens.css`.
**Bar used for ratings:** "Would a tender manager at a ₹20–200 Cr/year civil contractor pay for this screen and come back to it tomorrow?" A 7 is "good, not yet a reason to pay". A 10 is "the screen they open before their morning tea".

Implementation plan for everything here: [`plans/PLAN-3-UI-UX-DESIGN-SYSTEM-AND-WORKBENCH.md`](plans/PLAN-3-UI-UX-DESIGN-SYSTEM-AND-WORKBENCH.md). Sprint mapping: Phase A = S1, Phase B = S4 + S6, Phase C = S7 (see `plans/MASTER-EXECUTION-ROADMAP.md`).

---

## 0. Verdict

**Frontend today: 6.5 / 10.** The `ui-ux-rework` rebuild is a real step up from the 4/10 app in `docs/audit-2026-12/A4-frontend-ux-audit.md`. It has a calm token system, lazy routes, TanStack Query instead of a god-context, honest "Not found in document" defaults, verified citation chips, and costs printed on buttons. The Company forms and the Eligibility tab are genuinely good.

It is still not a product people pay for, for four reasons:

1. **The funnel leaks at every hand-off.**
   - The 25 signup credits are invisible.
   - The first paid check runs on an empty company profile.
   - The paid read hides the criteria it extracted.
   - A 402 sends the user to Billing with no way back.
2. **The tender page is a 7-tab document, not a decision tool.** The PDF opens as a modal overlay over the very list it is meant to prove. There is no Go/No-Go surface.
3. **Long AI jobs look frozen.** Eligibility, bid file and Ask show only a button spinner. The read uses regex-guessed steps. An SSE client exists but nothing uses it (`src/services/api.js:563-600`).
4. **A handful of real bugs sit on money paths.**
   - The Add-tender focus trap closes the dialog when you type a space.
   - The tender page loses its stage-select CSS on a direct load.
   - The Ask bar sits under the mobile tab bar.

**Target after PLAN-3: 9/10** (10 needs Hindi UI and WhatsApp, both out of scope for this plan).

---

## 1. Product representation: rethink

### 1.1 What the tender page is today

`src/screens/tender/TenderPage.jsx:86-136` stacks five things:
- a full-width header (title, status, stage select, next action, More menu);
- a `StageRail` (Estimate, Read, Eligibility, Bid file);
- a facts row (closes, value, EMD, fee);
- seven URL tabs: Overview, Eligibility, Documents to submit, BOQ, Changes, Bid file, Ask;
- one tab panel at a time (`TenderPage.jsx:69-71`).

The PDF is a 720 px modal `Sheet` that renders one server-made PNG per page (`src/screens/tender/PdfSheet.jsx:16-56`, `src/ui/index.jsx:308-327`).

This shape comes from the old "workspace" app. It treats the tender as a set of reports to read one by one. A tender manager does not read reports. They make **one decision**, "do we bid?", and then do **one job**: assemble a compliant submission before the deadline. Every one of the seven tabs is a fragment of that decision or that job:

| Tab | What it really is |
|---|---|
| Overview | inputs to the decision (dates, money, risks) |
| Eligibility | the decision itself |
| Documents | the submission job |
| Changes | inputs that invalidate the decision |
| BOQ | a pricing input to the decision, and part of the submission |
| Bid file | the submission job |
| Ask | a tool for checking any of the above |

The modal PDF has a cost. Proof is BidBharo's moat (clause-cited, page-verified requirements), and the modal makes checking that proof a four-step chore: open, read, close, next row. Nobody verifies 40 rows that way. So nobody verifies, and the citations stop being a reason to pay.

### 1.2 Verdict: keep, elevate, replace

| Element | Verdict | Reason |
|---|---|---|
| Eligibility bucket model (Real gaps / Missing paper / Check yourself / Met / Not applicable, `src/lib/eligibility.js:3-9`) | **Keep** | The best idea in the app. It sorts by what the user must do, not by what the AI found. It becomes the default filter set of the Workbench checklist. |
| Citation chip with verified/relocated/unverified states (`src/screens/tender/CitationChip.jsx`, `src/lib/citations.js`) | **Keep, enforce everywhere** | Honest and on-spec. Three surfaces bypass it today (§2.11, §2.14, §2.4). |
| Company profile screens (`src/screens/company/*`) | **Keep** | 8/10. They need bulk upload and polling, not a rethink. |
| Today as the morning landing (`src/screens/Today.jsx`) | **Keep** | Right sections, right order. It needs personalisation and the pipeline summary. |
| EMD and guarantees ledger (`src/screens/Instruments.jsx`) | **Keep** | No competitor ties EMD money to tenders. Make it reachable on mobile and feed it into the Brief ("cash you lock"). |
| Verdict stamp (`src/ui/index.jsx:135-155`) | **Elevate** | It is the brand's signature object. It moves to the top of every tender, inside the Decision bar and the Go/No-Go Brief. It must never be used for estimates (`Find.jsx:234` misuses it today). |
| Tenders board by `bid_stage` (`src/screens/Tenders.jsx:110-145`) | **Elevate** to a **Bid Pipeline Board** | Make it the primary "My tenders" view: drag-and-drop, a single Result column, a deadline calendar, `.ics` export, and card fields a manager scans (authority, ₹ value, EMD, days left, verdict). |
| PDF modal sheet (`PdfSheet.jsx`) | **Replace** | Becomes the persistent left pane of the Workbench, using pdf.js with a text layer, search, zoom, an outline and list-to-page sync. The PNG endpoint (`backend/app/api/tenders.py:489`) stays only as a fallback for scanned pages. |
| 7-tab tender page | **Replace** with the **Tender Workbench**: Decision bar on top, document on the left, Inspector on the right. The Inspector has four modes: Checklist, BOQ, Bid pack, Ask. | Overview, Eligibility, Documents and Changes collapse into one filterable, clause-cited **Checklist**. The decision and the evidence share one screen. |
| Overview tab | **Replace** with the **Go/No-Go Brief** | A 30-second executive verdict card. It is the first thing shown on every tender, before and after the eligibility payment (locked state before). |
| StageRail "Estimate" step (`StageRail.jsx:6`, `costState.js:21`) | **Remove** | It is always done and always free, so it carries no information for an uploaded NIT. The rail becomes Read, Eligibility, Bid pack. |
| One-click paid buttons in list rows (`Today.jsx:150`, `Tenders.jsx:135-137,174`) | **Replace** | List rows open the tender, and paid actions live only inside the tender, next to the evidence. This stops accidental 25/60-credit spends and the refund tickets that follow. |

### 1.3 The three new surfaces

#### A. Tender Workbench (desktop ≥ 1280 px)

```
┌───────────────────────────────────────────────────────────────────────────────────────────┐
│ ‹ Pipeline   Construction of Dispensary Building, Sector 21          CPWD Delhi Central  ⋯  │
│ ┌───────────────┐                                                                          │
│ │ LIKELY        │  Score 78/100  │ Closes Sat 21 Dec, 15:00  6 days │ EMD ₹2,50,000 (MSE:   │  ← Decision bar
│ │ ELIGIBLE      │                │ Pre-bid meeting Mon 16 Dec       │ NIT cl. 4.3 says no) │    sticky, e2
│ └───────────────┘  Blocks you: Similar work short by ₹38.0 L   [ Make bid pack — 60 credits ]│
├───────────────────────────────────────────────┬───────────────────────────────────────────┤
│ NIT_Dispensary.pdf ▾   p 14 / 162   − 100% +  │  Checklist   BOQ   Bid pack   Ask          │
│ ⌕ Search in document                           ├───────────────────────────────────────────┤
│ ┌ Outline ──────┐ ┌──────────────────────────┐ │ All 42  Blocking 2  Missing paper 5        │
│ │ 1 NIT         │ │ 3.2 Similar works        │ │ Check yourself 6  Met 27  Changed 2        │
│ │ 2 ITB         │ │ Three similar works each │ ├───────────────────────────────────────────┤
│ │  2.4 PQ  ●    │ │ of value not less than   │ │ ✕ Similar work (3 × 40%)        p.14 3.2 │
│ │ 3 GCC         │ │ ▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓▓  │ │   Need 3 × ₹1.94 Cr · You have 2 that fit │
│ │ 4 SCC         │ │ ▓▓▓ highlighted clause ▓ │ │   [Open p.14] [Fix: add a work] [Reviewed]│
│ │ 5 Specs       │ │                          │ │ ! Solvency certificate          p.15 3.5 │
│ │ 6 Schedule of │ │                          │ │   Paper missing · upload in Company       │
│ │   quantities  │ │                          │ │ ✓ Average turnover (3 FY)       p.14 3.1 │
│ │ 7 Forms       │ │                          │ │ ↻ Closing date  18 Dec → 21 Dec  Corri-1 │
│ └───────────────┘ └──────────────────────────┘ │ ...                                        │
└───────────────────────────────────────────────┴───────────────────────────────────────────┘
  ◀ drag handle (keyboard: ←/→ resize) ▶          j / k next / previous · n next blocking item
```

- Split is 56/44 by default and resizable (min 420 px per pane). The ratio persists per user in `localStorage` (layout preference only, not data).
- **Selecting a row** scrolls the PDF to the verified page and runs `bb-cite-reveal` on the exact snippet span.
- **Scrolling the PDF** marks the rows cited on the visible page (`bb-row-flash`).
- **Unverified rows** show the quote with the dashed amber "not found word-for-word" chip and **no page jump**, as the CLAUDE.md rule requires: only verified pages reach the UI.
- **1024–1279 px:** the outline collapses to an icon rail, and the split goes to 50/50.
- **< 1024 px:** a single pane with a segmented control, Checklist | Document. Tapping a citation switches to Document at the page. A "Back to item" chip returns you to the row.

#### B. Go/No-Go Decision Brief (first view of every tender)

```
┌ Decision brief ───────────────────────────────────────────────── checked 12 Dec, 14:05 IST ┐
│                                                                                            │
│  ┌──────────────┐   Worth bidding?          Cash you lock            Time                  │
│  │   LIKELY     │   Value      ₹4.85 Cr     EMD ₹2,50,000 no MSE wvr Closes  21 Dec 15:00 │
│  │   ELIGIBLE   │   Your bid capacity       Tender fee  ₹1,180         6 days 4 hours      │
│  └──────────────┘              ₹9.10 Cr     Perf. security 3%        Pre-bid 16 Dec 11:00  │
│   Score 78 / 100    Headroom   ₹4.25 Cr     ≈ ₹14.55 L at award      Queries by 15 Dec    │
│                                                                                            │
│  Blocks you (2)                                 Watch before you price (3)                 │
│  ✕ Similar work: need 3 × ₹1.94 Cr     p.14     ! LD 0.5% per week, cap 10%       p.61     │
│  ✕ Solvency certificate ₹2.4 Cr missing p.15    ! No price escalation clause       p.88     │
│                                                 ! 18 BOQ items with unit "LS"      BOQ      │
│  Changed by corrigendum (1): closing date 18 Dec → 21 Dec               Corri-1 p.2         │
│                                                                                            │
│  Next step: add 1 completed work above ₹1.94 Cr, then re-check (free)   [ Add a work ]      │
└────────────────────────────────────────────────────────────────────────────────────────────┘
```

- **Before eligibility is paid** (business rule: paid results are never shown before payment):
  - The stamp slot shows a navy-wash "Not checked yet" plate.
  - "Blocks you" becomes a rules teaser: "14 rules found: 4 financial, 5 experience, 5 documents. See which you meet: 25 credits, re-checks free."
  - Dates, money, risks and corrigenda come from the paid **read** stage, so they show in full.
- **Data contract:** `GET /api/tenders/{id}/brief`, built in S4 under PLAN-2. The response shape is in PLAN-3 Task B1. `verdict` is `null` until eligibility is paid, and the server enforces that.

#### C. Bid Pipeline Board (`/tenders`, default view)

```
 Pipeline     [ Board ] [ List ] [ Calendar ]     Closing within: 7 days ▾   State ▾   Portal ▾   ⌕
┌ Shortlisted 4 ─┬ Reading 1 ────┬ Deciding 3 ────┬ Preparing 5 ───┬ Submitted 6 ──┬ Result 9 ──────┐
│┌──────────────┐│┌─────────────┐│┌──────────────┐│┌──────────────┐│               │ Won 2  Lost 6  │
││CPWD Delhi    │││PWD Lucknow  │││NHAI PIU Agra │││MES Pune      ││               │ Dropped 1      │
││Dispensary,   │││Road repair  │││Toll plaza    │││Barrack block ││               │┌──────────────┐│
││Sector 21     │││Pkg 4        │││canopy        │││              ││               ││Won · ₹3.1 Cr ││
││₹4.85 Cr      │││Reading p.62 │││₹12.4 Cr      │││₹2.2 Cr       ││               ││L1 gap −2.4%  ││
││EMD ₹2.5 L    │││of 140  ▓▓░░ │││EMD ₹24.8 L   │││EMD ₹4.4 L    ││               │└──────────────┘│
││6 days        │││             │││● Likely elig.│││Bid pack 2/9  ││               │                │
│└──────────────┘│└─────────────┘│└──────────────┘│└──────────────┘│               │                │
└────────────────┴───────────────┴────────────────┴────────────────┴───────────────┴────────────────┘
```

- **Columns** map to existing `bid_stage` values (`src/data/tender.js:3-11`) plus one new value:

  | Column | Source |
  |---|---|
  | Shortlisted | new `bid_stage='shortlisted'` (free, from Find) |
  | Reading | derived from `status in (pending, processing)`; system-owned, no drop |
  | Deciding | `new` + `reviewing` |
  | Preparing | `preparing` |
  | Submitted | `submitted` |
  | Result | `won` / `lost` / `dropped` |

- **Drop rules:**
  - Dropping into Result opens the existing OutcomeDialog (`src/screens/shared/TenderBits.jsx:18-120`).
  - Dropping into Preparing on a NOT_ELIGIBLE verdict asks for confirmation.
  - Keyboard DnD: Space to pick up, arrow keys to move, Space to drop, Esc to cancel.
- **Calendar:**
  - Desktop shows a month grid: closing (saffron), pre-bid meeting (navy), EMD/BG expiry (amber).
  - Mobile shows an agenda list.
  - Every event has "Add to calendar" (`.ics`, generated in the browser).

---

## 2. Page-by-page audit

Each screen lists the current rating, its flaws with `path:line`, and a 10/10 spec. Ratings in parentheses after a sub-screen are its own.

### 2.1 App shell — `src/app/AppShell.jsx`, `shell.css`, `Notifications.jsx` — **6/10**

**Good:**
- skip link (`AppShell.jsx:104`);
- 232 px rail with an active-tender count (`106-120`);
- global "Add tender" (`127`);
- credits pill (`129-136`);
- global 402 and suspended dialogs (`79-88, 172-179, 310-335`);
- Add dialog with a real `<button>` dropzone (`259-271`) and a "No PDF yet? Pick an open tender" escape (`302-304`).

**Flaws:**
- **P1 focus-trap bug.** `AddTenderDialog` builds a new `close` each render (`AppShell.jsx:210-213`) and passes it as `onClose` (`245`). `useOverlay` depends on `[open, onClose]` (`src/ui/index.jsx:251-282`), so the trap re-runs on every keystroke and on every 5 s tender poll (`src/data/hooks.js:36`, mounted by `AppShell.jsx:74`). Focus jumps to the X button. A typed space then closes the dialog and drops the chosen files.
- **Mobile nav gaps.** `MOBILE_NAV` has 4 items (`52-57`), so EMD and guarantees and Admin are unreachable below 1024 px (`shell.css:128-130`).
- **Breakpoint mismatch.** Bottom tabs show below 1024 px, but the page bottom padding only applies below 768 px (`ui.css:742-743`). Between 768 and 1023 px, content hides under the tab bar.
- **Toasts at a fixed `bottom:16px`** (`ui.css:601-605`) overlap the tab bar.
- **Sign-out leaves cached data.** Shell sign-out doesn't clear the query cache (`AppShell.jsx:97-100`; Settings does, `Settings.jsx:163-167`). On a shared office PC, the next user sees the previous tenders and balance.
- **Theme items have the wrong role.** They are `menuitem` with `aria-checked` (`AppShell.jsx:148-150`); they should be `menuitemradio`.
- **Bell popover.** It is `role="dialog"` with no focus move (`Notifications.jsx:42`). It vanishes on API error (`26`). Its saffron dot is 2.34:1 in dark mode (`shell.css:169`).
- **Two 59 KB logo WebPs are downloaded** to draw a 30 px mark (`AppShell.jsx:37-38`, `shell.css:25-27`).
- **Low-credit pill turns "low" only below the read cost** (`131`), not the eligibility cost.

**10/10 spec:**
- **Rail:** Today, Find tenders, Pipeline, EMD and guarantees, Company, then a separator, Billing and Settings, then Admin (role-gated). Each item has a count badge where it is actionable (Pipeline: closing ≤ 7 days, in saffron; EMD: refunds due).
- **Top bar:** page title on the left (spec `UX_SPEC.md:53`), global search (⌘K, tenders by name, ref or authority), Add tender, bell, credits pill, account.
- **Credits pill:**
  - Shows "142 credits".
  - "Low" state when the balance is below 25 (the eligibility cost from `/api/plans/credits` `costs`).
  - `bb-credit-tick` runs on change.
  - Click opens a popover with the balance, "≈ 1 full tender", the last 3 ledger rows and "Buy credits".
- **Mobile:** 5 bottom tabs (Today, Find, Pipeline, Company, More). "More" opens a Sheet with EMD and guarantees, Billing, Settings, Admin and Sign out. Bottom padding, toasts, sticky bars and the Ask bar all offset by `--tabbar-h` below 1024 px.
- **Bell:** a non-modal popover (`role="region"`) with "See all" going to `/notifications`. On error it shows "Couldn't load alerts. Retry" instead of vanishing.
- **Logo:** one inline SVG using `currentColor` for both themes.

### 2.2 Landing — `src/screens/public/Landing.jsx` — **7/10**

**Good:**
- a real sample eligibility sheet, labelled "Illustration, not a live tender" (`23-69, 30`);
- five priced steps (`72-78`);
- glossary terms (`80-87, 203-218`);
- sources (`220-232`) and a price table (`234-257`);
- an honest FAQ, including MSE-for-works (`140-145`);
- no fake stats or testimonials.

**Flaws:**
- **Promise gap.**
  - "Check a tender free" (`162, 296`) leads to `/try`, which only *reads* the tender.
  - The H1 "Know if you can bid before you spend a rupee" (`169`) is false, because the verdict costs 25 credits.
- **The strongest hook is never mentioned:** signup grants 25 credits (`backend/app/core/config.py:127`), exactly one eligibility check.
- **"Free to add"** (`73`) is false: adding a tender *is* reading it, at 15 credits (`AppShell.jsx:252-254`).
- **File-size limits disagree:** 20 MB here (`178`), 50 MB in the app (`AppShell.jsx:186`), 25 MB in the spec (`UX_SPEC.md:87`).
- **Hardcoded prices** (`89-94`) can drift from `/api/plans`.
- **Client-only SEO.** Titles and canonicals are set in JS (`src/lib/useTitle.js:5-9`), with no prerender.
- **Six ad-hoc breakpoints** in `public.css` (`66, 84, 134, 158, 270, 296, 597`).

**10/10 spec:**
- **Hero** (`--grad-hero` with the 32 px drawing-sheet grid at 5%):
  - H1: "Know in 2 minutes if a tender is worth bidding."
  - Sub: "Upload the NIT. We read every page, check your papers against each rule, and show the clause behind every answer."
  - Primary CTA: "Read a tender free". Secondary: "Free account = 1 eligibility check + 1 free read a day" (25 welcome credits, granted after email verification).
- **Right of hero:** the live sample *Decision Brief* (the §1.3 B layout, static data, labelled as a sample). The verdict stamp plays `bb-stamp-press` once on load. This is the page's single orchestrated moment.
- **Proof strip:**
  - "Every answer shows its page" demo: a 3-row checklist and a PDF thumbnail. Hover a row and the cite highlights.
- **Price block from `/api/plans`:**
  - "₹ per full tender" computed from `/api/plans` (pricing v2: ₹249/100, ₹1,199/600, ₹2,999/1,800, ₹6,999/5,000 credits; a full tender = 100 credits).
  - The refund rule and the free daily read.
- **Prerender:** add `vite-plugin-prerender` or a static `prerender.mjs` that renders `/`, `/pricing`, `/privacy`, `/terms` and `/refunds` to HTML at build. It is cheap and fixes SEO.
- **Breakpoints:** use the app's two breakpoints (1023/767) everywhere.

### 2.3 Pricing — `Pricing.jsx` — **6/10**

**Good:** a "what a credit buys" table (`80-107`), packs from the API with a GST note (`28-62`), the refund rule (`113-115`).

**Flaws:**
- **Hardcoded costs:** 15/25/60/1 (`10-15`).
- **No value anchor.** No ₹ per tender, and no "≈ N full tenders" (Billing has it, `Billing.jsx:142-143`).
- **No buy action on the cards** (`45-57`).
- **No free credits or sample output.**

**10/10 spec:**
- **Pack cards:**
  - Price incl. GST.
  - "≈ N full tenders".
  - Price per full tender in large Plex Mono.
  - A "Buy" button on each card, which goes to signup with `next=/billing?pack=<id>` for guests.
- **"What a credit buys" table** from server `costs`, plus a "What's free" list:
  - 1 tender read a day;
  - company setup (30 documents/day);
  - re-runs;
  - failed stages refunded automatically.
- **One sample artifact per stage**, behind thumbnails: Read summary, Eligibility checklist, Bid pack index.

### 2.4 Try (guest read) — `Try.jsx` — **7/10**

**Good:**
- keyboard dropzone (`230-247`);
- quota check with "next one in about N hours" (`16-21, 157-161, 216-224`);
- cause-specific errors (`23-58`);
- neutral requirement rows (`107`);
- trial carry-over into a new account (`133-135`, `SignIn.jsx:98-113`, `guestTender.js`).

**Flaws:**
- **Two-step start:** pick a file, then press "Read this tender" (`274-277`).
- **One blocking request** with "Keep this tab open" (`271-273`) and no progress.
- **Raw `p. N · cl. X`** (`113`) bypasses `lib/citations.js`, which breaks the verified-pages rule.
- **The CTA hides the free credits** (`135`).
- **Capped at 6 requirements and 4 risks** (`67, 84`) with no "9 more in your account" teaser.
- **PDF only** (`24`).

**10/10 spec:**
- Reading starts when the file is dropped.
- A progress list streams through the guest SSE path (the same `bb-stream-step` UI as the app), with step names, a page counter and an ETA.
- Results use `CitationChip` (verified only).
- The footer teaser reads: "Showing 6 of 15 rules and 4 of 9 risks. Create a free account to keep this tender and check it against your papers (1 check included)."

### 2.5 Sign in / Create account — `SignIn.jsx` — **8/10**

**Good:**
- Google first (`325-327`);
- email code by default with `one-time-code` (`343-372`) and a 30 s resend (`12, 376-385`);
- company name only at signup (`275-279`);
- consent unticked (`44, 297-302`);
- safe `next` (`16-18`);
- precise Google failure copy (`152-185`).

**Flaws:**
- **No phone or WhatsApp OTP** for a WhatsApp-first audience (`UX_SPEC.md:9`).
- **Inconsistent company requirement:** the email path requires a company name (`208`), the Google path doesn't (`134`).
- **The subtitle "No card needed"** (`312-314`) omits the 25 credits.
- **Trial users skip setup** and land on the tender (`105`), then reach a paywall with an empty profile.

**10/10 spec:**
- **Subtitle:** "Free account = 1 eligibility check + 1 free read a day." (25 welcome credits, granted after email verification.)
- **After signup, show a 3-field Readiness step (skippable)** before routing to the trial tender:
  - turnover for the last 3 FY (one combined field accepting "4.85 cr");
  - largest completed work (value and year);
  - "Are you an MSE (Udyam micro or small)?"
- These three numbers drive 70% of verdicts. The step uses the existing `MoneyField` parsing (`src/screens/company/shared.js:63-68`).
- The Google path asks for the company name on first sign-in.
- Phone OTP is listed as Later (needs an SMS provider).

### 2.6 Legal, Contact, 404 — **7/10**

- Contact is mailto only (`Legal.jsx:11, 238-280`).
- The grievance officer is conditional (`103-106`).
- 404 is on spec.

**10/10 spec:** a contact form (`POST /api/contact`, rate-limited) plus a phone number. Business details come from `src/lib/site.js` once the owner supplies them (`docs/ROADMAP_STATUS.md:51`).

### 2.7 Today — `Today.jsx` — **7/10**

**Good:**
- setup checklist with deep links (`14-22, 102-120`);
- closing-soon rows with countdown, verdict and next step (`122-156`);
- needs attention (`50-85, 158-174`);
- credits as "≈ N tenders" (`178-186`);
- EMD locked (`251-267`);
- bid record with the L1 gap (`225-248`).

**Flaws:**
- **One-click 25/60-credit spends from a list row,** with no confirm (`150`).
- **"New matches" are hardcoded** to `{category:'works', sort:'newest'}` (`197`) and link to a search, not the listing (`209`). The section silently hides on error (`198`).
- **The whole page waits for the vault** (`31`). A vault error shows "0 of 4 done" (`42`).
- **"Closing soon" is every open tender** (`45-48`).
- **On mobile the aside stacks last** (`screens.css:110-112`).

**10/10 spec:**
- **Top: "This week"** strip with 7 day-columns of deadlines and pre-bid meetings (shares the Calendar event builder).
- **Left column:**
  1. "Decide today": tenders in Deciding with ≤ 10 days left, each showing verdict, days left and top blocker. The row click opens the Brief; there is no paid button in the row.
  2. "Needs attention": failed reads with a retry link, corrigenda since yesterday, documents expiring before a bid's closing date.
  3. "Preparing": bid pack progress, e.g. "2 of 9 forms ready".
- **Right column:**
  - credits;
  - EMD locked and refunds due;
  - win rate and average gap to L1;
  - "New matches" from saved searches (personalised by `states_of_interest` and category from the company profile), each with a free **Shortlist** action.
- **States:**
  - Each section renders its own skeleton and error. The vault no longer gates the page.
  - Empty state: "No tenders yet. Read one free today, or shortlist from Find."
- **Mobile order:** Decide today, Needs attention, This week, New matches, Credits.

### 2.8 Find tenders — `Find.jsx`, `find/SavedSearches.jsx` — **7/10**

**Good:**
- filters in the URL (`47-71`), debounced search (`80-84`);
- the estimate is labelled "Estimate" with a "Why" panel (`223-236, 258-288`);
- saved searches with a 07:30 digest (`144-145`);
- a 503 that suggests uploading a PDF (`156-157`).

**Flaws:**
- **No free shortlist.** The only row action is the paid "Read tender" (`244`).
- **No preview of listing details** before paying (`213-222`), and the portal link is an unlabelled icon (`238-242`).
- **Unlabelled filters:** selects lose their visible label once set (`186-191`).
- **`STATES` has 23 entries** (`12-17`). Missing: most of the North East, Puducherry, Chandigarh, Ladakh, "Central / CPPP".
- **Category silently defaults to `works`** (`45`), which hides GeM goods suppliers.
- **`VerdictStamp` on an estimate** (`234`), which breaks the spec reservation (`UX_SPEC.md:199`).
- **"N on this page look like a fit"** (`169`) is confusing.
- **Saved-search delete has no confirm** (`SavedSearches.jsx:95-97`).
- **Digest consent bug** (backend). The digest needs `tender_alerts_opt_in`, which only gets set by the unticked marketing box (`backend/app/services/alerts.py:187-188`, `SignIn.jsx:44`). Yet this screen promises "Email me new matches every morning" (`SavedSearches.jsx:43,66-67`). Fixed in S0, PLAN-4.

**10/10 spec:**
- **Layout:** left filter column on desktop (visible labels; all 36 states/UTs + "Central (CPPP)"; category with no hidden default; value band; closing within; portal), and a results list on the right.
- **Each result card shows:**
  - authority, title, state;
  - ₹ value and EMD in Plex Mono;
  - closing countdown;
  - an **estimate pill** (outline style, never the stamp) with "Why";
  - **Shortlist (free)** as secondary, which moves it to Pipeline → Shortlisted;
  - **Read tender, 15 credits or today's free read** as primary.
- **Row expand** shows the listing detail (work description, documents list, corrigenda count from ITR) before any payment.
- **Saved search dialog** names the email time and states whether alerts are on for this account. Delete asks for confirmation.

### 2.9 Pipeline (My tenders) — `Tenders.jsx` — **6/10**

**Good:**
- board by `bid_stage` with counts and hints (`110-145, 14-22`);
- view kept in the URL (`35, 40-44`);
- closed tenders collapsed (`99-103`);
- outcome capture (`TenderBits.jsx:18-120`).

**Flaws:**
- **No drag-and-drop:** cards move via a select (`133`).
- **Won, Lost and Dropped are three columns** (`111`), not one Result column (`UX_SPEC.md:116`).
- **Cards miss key fields:** no authority, EMD or processing state, and value falls back to `''` (`127-130`).
- **The list lacks EMD and Eligibility columns** (`UX_SPEC.md:118` vs `153-161`).
- **Mobile defaults to a 6-column table** (`35, 151`; `innerWidth` read once).
- **Missing filters:** no "Closing within", stage or portal filter.
- **No calendar.** `grep calendar|draggable|.ics` across `src/` finds nothing.
- **Paid buttons on every card** (`135-137, 174`).
- **No in-page Add tender** (`63-68`).

**10/10 spec:** the §1.3 C Board, plus:
- **List view** columns: Tender, Authority, ₹ Value, EMD, Closes, Verdict, Stage. Sortable, with numbers right-aligned in Plex Mono. Phones get cards.
- **Calendar view:** month and agenda, plus `.ics`.
- **Bulk select:** move stage, export CSV.
- **"Add tender"** in the page header.
- **Empty board:** "Shortlist tenders from Find, or upload an NIT. Your first read today is free."

### 2.10 Tender page shell — `TenderPage.jsx`, `StageRail.jsx`, `TenderBits.jsx` — **6/10**

**Good:**
- header with back link, authority, ref and portal (`86-110`);
- L1-gap outcome line (`204-216`);
- one primary next action (`96-108`);
- "Not found" facts (`114-128`);
- honest delete copy (`159`).

**Flaws:**
- **Header not sticky** (`tender.css:2-5`; spec `UX_SPEC.md:125`).
- **Tabs lack `role="tab"`/tablist,** with an orphan tabpanel and no arrow keys (`69, 130-135`). `TabList` exists (`src/ui/index.jsx:404-417`).
- **Seven tabs** with a hidden scrollbar on mobile (`ui.css:438-446`).
- **Processing steps are regex-guessed** (`170`) and "Ready" never shows. Updates come from a 4 s poll (`hooks.js:45`).
- **Failed view.** The refund copy can be untrue (`191-193`). "Upload again" opens a blank dialog (`198`).
- **CSS split bug.** `.stage-select` and `.form-grid` live in `screens.css:3,130`, but the chunk imports only `tender.css` (`TenderPage.jsx:20`). On a direct load the stage select is full-width (`ui.css:217`) and the OutcomeDialog grid collapses.
- **Meaningless "Estimate" step** (`StageRail.jsx:6`).
- **Bid file upsold on NOT_ELIGIBLE** (`src/data/tender.js:72-74`).
- **Static "Reading…" icon:** no spin class (`TenderBits.jsx:12`).

**10/10 spec:** the Workbench in §1.3 A.
- **Decision bar** (sticky, `--e2`, glass on scroll) holds:
  - the verdict stamp;
  - the score;
  - closing date and countdown;
  - EMD with exemption status quoted from the NIT clause (MSE EMD exemption is never assumed for works; the UI shows the clause, or "NIT silent: confirm with the department");
  - the top blocker;
  - one primary action chosen by `nextAction` (NOT_ELIGIBLE gives "Fix blockers", not "Make bid pack").
- **The StageRail** shrinks into the Decision bar as three dots (Read, Eligibility, Bid pack) with `bb-stage-advance`.
- **Processing view:**
  - streamed steps from `GET /api/tenders/{id}/events`: Reading pages (p 62 of 140), Finding sections, Extracting rules, Checking every quote, Done;
  - ETA from server `eta_s`;
  - partial facts fade in as they arrive.
- **Failed view:**
  - states the exact refund from the server (`refunded_credits`);
  - "Upload again" pre-fills the name and replaces the files on the same tender.

### 2.11 Overview tab → Go/No-Go Brief — `OverviewTab.jsx` — **7/10**

**Good:**
- "Not found in document" (`11, 23-25`);
- verified fact citations (`27-31, 94-106`);
- glossary (`104-114`);
- "Record EMD paid" into the ledger (`125-141`).

**Flaws:**
- **Requirements are never listed after the paid read** (`43-121`), though `t.requirements` is loaded (`data/tender.js:59`) and Try shows them free (`Try.jsx:104-118`). This is the conversion-critical flaw: the user can't see what the 25-credit check covers.
- **No Go/No-Go card.**
- **Risk page chips are raw pages** (`63, 68`), not `CitationChip`.
- **The documents panel is a count** (`78-86`).

**10/10 spec:** replaced by the Brief (§1.3 B). Under it sits a "Rules found in this NIT" list grouped by category. Each rule shows its verbatim clause and a verified chip, with no met/not-met before payment. That is read-stage data, so it is allowed.

### 2.12 Eligibility tab → Workbench Checklist — `EligibilityTab.jsx`, `lib/eligibility.js`, `Paywall.jsx` — **8/10 (best screen)**

**Good:**
- decision buckets and mandatory-first sort (`eligibility.js:3-34`);
- disqualifiers with a ₹ shortfall (`EligibilityTab.jsx:170-191`);
- "How to fix" deep links (`25-30, 215-225`);
- draft pre-bid question (`226-236`);
- verdict stamp animation (`92`);
- re-check-free note (`49, 146-148`).

**Flaws:**
- **Paywall has no teaser** (`56-69`; `Paywall.jsx:19`), no profile-readiness check, and no "re-checks are free".
- **"Verified · full NIT + your papers" shows unconditionally** (`94`; `TenderBits.jsx:15`), even on UNVERIFIED rows. That is an overclaim.
- **Mobile hides Required and You have** (`tender.css:155-157`).
- **Fix links leave the tender with no `next`** (`197, 223`).
- **`aria-expanded` without `aria-controls`** (`181`), and the header row is `aria-hidden` (`123-125`).
- **No filter, search, export or "mark reviewed".**
- **Clause text only behind the chip** (`UX_SPEC.md:143`).

**10/10 spec:** this becomes the Workbench **Checklist** mode.
- **Unified items:**
  - eligibility rules, documents to submit, dates and money facts, risks, corrigendum changes;
  - built by `buildChecklist()` (PLAN-3 Task B9).
- **Filter chips with counts:** Blocking, Missing paper, Check yourself, Met, Changed, Reviewed.
- **Each row:**
  - status icon and title;
  - Required vs You have (always visible, wrapping on mobile);
  - a one-line clause excerpt;
  - the verified chip;
  - actions: Open page, Fix (with `next=/tenders/{id}/checklist?item=<id>`), Mark reviewed (stored per user).
- **Header tag** states real coverage, e.g. "38 of 42 rules verified against the NIT text."
- **Export:** CSV or print of the checklist.
- **Paywall plate** at the top of the right pane before payment:
  - "14 rules found: 4 financial, 5 experience, 5 documents";
  - a readiness line: "Your profile: 3 of 4 basics done. Add turnover to get a useful result" (links to the ReadinessGate);
  - "See which you meet: 25 credits. Re-checks are free. Refunded automatically if it fails."

### 2.13 Documents tab → Checklist filter "Documents" — `DocumentsTab.jsx` — **5/10**

**Good:** merges `key_documents_required` with mandatory document rules (`31-42`); "Print checklist" (`63`).

**Flaws:**
- **A client-side fuzzy match decides "Ready"** (word overlap ≥ 0.5, `8-26, 68`). This breaks "server is truth" (`UX_SPEC.md:26,29`).
- **Expiry is checked against today,** not the closing date (`54`).
- **No vault loading state:** rows flash "Missing" (`29-30`).
- **No Cover 1 / Cover 2 grouping,** and no in-place upload (`77`).

**10/10 spec:**
- Document readiness comes from the server (the PLAN-2 Bid Pack v2 annexure checklist, `bid_pack_items`).
- Rows are grouped by envelope: Cover 1 technical, Cover 2 financial, Online forms.
- Expiry is checked against `closing_at`.
- Drop a file on a row to upload it into the Company vault, linked to the item.
- A loading skeleton shows per group.

### 2.14 BOQ — `BoqTab.jsx` — **6/10**

**Good:** empty state with upload (`22-28`), corrigendum badge per item (`68`), Excel download (`30-39, 47`), total row (`77-82`).

**Flaws:**
- **₹ columns are left-aligned** (`56-73`; `ui.css:78-81` sets only tabular figures).
- **No sticky header, search or virtualisation** for 300+ items.
- **No rate entry or quote help.**

**10/10 spec (S3 data from PLAN-2 BOQ analyzer):**
- **Table:** `Table` primitive, sticky header, right-aligned Plex Mono amounts, virtualised over 150 rows, search, section grouping.
- **Findings column** with icons:
  - unit mismatch;
  - "LS" item;
  - missing spec;
  - abnormal rate vs the schedule of rates (where available);
  - changed by corrigendum.
- **"Quote sheet"** sub-mode: enter rates or a % above/below the estimate. It shows the total live and exports the GePNIC-compatible `.xls` layout.

### 2.15 Changes — `ChangesTab.jsx` — **6/10**

**Good:** Was/Now diff (`47-50`), impact badges (`7-13`), explanatory empty state (`23-28`).

**Flaws:**
- No page citations, and no link to affected rules.
- The date is the upload date, not the corrigendum date (`44`).
- A changed closing date isn't reflected in the header.

**10/10 spec:**
- Becomes the "Changed" filter in the Checklist, plus a Brief line.
- Each change shows field, Was and Now, a corrigendum page chip and the affected rules.
- A deadline change updates the Decision bar with a saffron "Changed" badge for 7 days.

### 2.16 Bid file → Bid pack mode — `BidFileTab.jsx` — **5/10** (on the highest-revenue stage)

**Good:** "Check eligibility first" (`38-40`), DOCX versions table (`89-111`), final check grouped by severity (`113-146`).

**Flaws:**
- **Download only,** with no preview, no "N fields to fill before you sign" (`UX_SPEC.md:147`) and no ZIP.
- **Final check is a bare mutation, lost on navigation** (`hooks.js:155-157`).
- **Plain-text clause refs** (`140`).
- **Spinner-only generation** (`81-84`; `hooks.js:142-153`).
- **Offered after a failing verdict** (`data/tender.js:72-74`).

**10/10 spec:**
- **Bid pack index** mirrors the NIT's own annexure list, in envelope order. Each item shows source clause (chip), status (Generated / Needs your input / Upload from vault / Missing) and a preview.
- **"Fill before you sign":** a counter and a guided list of `[[ACTION REQUIRED]]` fields.
- **Generation streams per document** (step list).
- **The final check result persists** (server-stored, PLAN-2). Findings link to the clause and the generated paragraph.
- **"Download all (ZIP)"** plus per-file DOCX/PDF.
- **Pre-bid queries table** (from the eligibility stage, PLAN-2), with copy and email buttons.

### 2.17 Ask — `AskTab.jsx` — **5/10**

**Good:** suggested questions (`8-14, 64-73`), cost under the button (`93-96`), question restored on error (`54-58`).

**Flaws:**
- **No streaming or stop button** (`UX_SPEC.md:148`).
- **`pre-wrap` plain text** (`tender.css:135`).
- **Raw citation pages, unfiltered** (`48-51, 80`).
- **History only in sessionStorage** (`16, 23-36`).
- **Chips spend a credit on one tap** (`69`).
- **Ask bar hidden under the mobile tabs** (`tender.css:137`, `shell.css:136-147`).

**10/10 spec:**
- Streaming answer via `POST /api/rag/{id}/query` with `Accept: text/event-stream` (events `token`, `citations`, `done`, `error`) and a Stop button.
- Safe markdown-lite rendering (lists, bold, tables of numbers).
- Citations appear only as verified chips, and clicking one drives the PDF pane.
- History persists server-side (existing `conversations_and_messages` table).
- Chips fill the input and never auto-send.
- The cost line reads "Free: 14 of 20 questions left on this tender" (first 20 questions per paid tender free, `pricing.question_free_per_tender`), then "1 credit per question".

### 2.18 Company — `Company.jsx` + `company/*` — **8/10**

The shell has a completeness meter with clickable gaps (`Company.jsx:20-57`) and correct ARIA tabs with roving tabindex (`84-99`).

**Details (8):**
- Good: GSTIN/PAN/Udyam validation with a PAN-in-GSTIN cross-check (`Details.jsx:38-54`), touched-only errors (`95-103`), dirty indicator (`208-212`).
- Flaws:
  - No GSTIN lookup.
  - Switching tabs unmounts the form and drops edits (`Company.jsx:101`; the guard covers only unload, `shared.js:26-36`).

**Finances (9):** 3 FY prefilled (`Finances.jsx:13-31`), "4.85 cr" parsing (`shared.js:63-68`), best year and 3-year average (`180-189`). Flaw: no fill from an uploaded CA certificate.

**Works (7):**
- Flaws:
  - no certificate-attached column (`UX_SPEC.md:162`);
  - year-only completion, so "last 7 years" rules are ambiguous;
  - no JV share %.

**Documents (7):**
- Flaws:
  - one file per click (`Documents.jsx:129-159`);
  - analysis status never polls (`data/company.js`), so "Reading the file…" sticks;
  - no manual expiry entry or preview.

**Letterhead (7):** `apply_mode` has no control (`Letterhead.jsx:12`).

**10/10 spec:**
- **Header:** "Profile readiness 72%: what's missing changes 3 verdicts" (computed against the user's tenders in Deciding).
- **Documents:**
  - multi-file drag-and-drop with a per-file queue;
  - 2 s polling while any file is `analysis_status in (queued, processing)`;
  - inline expiry editor;
  - preview Sheet;
  - "30 free reads today, 22 left" meter.
- **Works:**
  - completion month and year;
  - certificate column;
  - JV share %;
  - "Similar to" tags (building, road, bridge, water, electrical).
- **Unsaved edits** survive tab switches (form state lifted to the Company shell, guarded with a confirm).
- **New `Profile` facts** from PLAN-2 (`0013_company_profile_v2`): MSE category, Udyam validity, DPIIT startup, states of interest, contractor enlistments, local content %.

### 2.19 EMD and guarantees — `Instruments.jsx`, `instruments/InstrumentDialog.jsx` — **7/10**

**Good:**
- summary strip (`52-58`) and filter chips (`60-64`);
- expiry warnings (`108-117`);
- "Mark refunded" (`119-123`);
- a consequence-stating delete (`131-141`);
- mode-dependent fields (`InstrumentDialog.jsx:7-8, 104-116`).

**Flaws:**
- **Unreachable on mobile** (`AppShell.jsx:52-57`).
- **The row menu is clipped** inside `.table-wrap{overflow-x:auto}` (`Instruments.jsx:66, 126-130`; `ui.css:407`).
- **Wide table on phones,** and no export.

**10/10 spec:**
- **Top strip:** Money locked, Refunds due (saffron if more than 30 days), Expiring in 30 days.
- **Table:** right-aligned amounts, portal-rendered row menu, and a link to the tender's Brief.
- **Phones get cards.**
- **CSV export** "for your accountant".
- **Refunds due:** "Draft refund request letter" (a deterministic template on the letterhead).

### 2.20 Billing and credits — `Billing.jsx`, `billing/billing.css` — **7/10**

**Good:**
- balance as "≈ N tenders" (`56-73`);
- packs with GST, reads and runs (`108-160`);
- UPI-first Razorpay (`services/razorpay.js:228-244`);
- clear outcomes (`413-447`);
- plain-language ledger (`24-51, 172-247`);
- printable invoice (`250-329`).

**Flaws:**
- **No return to the task after a 402** (`AppShell.jsx:324` routes without `next`).
- **Weak pricing cues:** no ₹/credit or ₹/tender, and "Recommended" isn't usage-based.
- **The invoice always shows CGST+SGST** (`311-316`; a backend GST fix lives in PLAN-5).
- **Razorpay theme `#0362CE`** (`razorpay.js:262`) instead of navy `#0E3A8A`.

**10/10 spec:**
- **After a 402,** `/billing?next=/tenders/{id}/checklist&action=eligibility` shows a Notice: "You need 25 credits to check eligibility on 'Dispensary, Sector 21'."
- **After payment,** a success panel with "Back to tender: check eligibility now" runs the stage on click. It does not auto-charge.
- **Pack cards:** ₹ per full tender, and "Recommended" computed from the last 30 days of usage.
- **Ledger:** filters (Purchases, Spent, Refunds) and CSV.
- **Razorpay theme** `#0E3A8A`.

### 2.21 Settings — `Settings.jsx` — **7/10**

**Good:** profile (`39-80`), email preferences saved on toggle (`82-134`), theme (`136-153`), sign out everywhere (`163-177`).

**Flaws:**
- No team and roles.
- No WhatsApp or SMS, and no language choice.
- The label "Tender alerts and deadline reminders" is wrong: reminders ignore it (`backend/app/services/reminders.py:115-118`).

**10/10 spec:** sections for Profile, Notifications (per-flow toggles mirroring PLAN-4 flow keys, with honest labels), Appearance (default **System**, not Light, `ThemeContext.jsx:8`), Team (S7) and Security (sessions, sign out everywhere).

### 2.22 Admin — `src/pages/Admin.jsx`, `src/components/admin/*` — **4/10**

**Flaws:**
- **Outside the design system:** 309 `style={{` objects, 41 hex and 26 rgba values, no `src/ui` imports.
- **Its own toast** (`Admin.jsx:104-110, 465`).
- **Modals without `role="dialog"`, Esc or a focus trap** (`AdminModals.jsx:26-42`).
- **Tabs not in the URL** (`Admin.jsx:38`).
- **Placebo settings:** Economics and Governance save values nothing reads (prices are hardcoded in `backend/app/services/credits.py:31-38`).
- **A failed settings fetch** shows defaults that overwrite real values on Save (`Admin.jsx:72-93, 264-265`).
- **Fake plans are injected on error** (`164-217`).
- **A metrics error shows ₹0.00** (`AdminOverviewTab.jsx:24, 40`).
- **`ADMIN_EMAILS` ship in the bundle** (`Admin.jsx:27-32`).
- **Superadmin is denied** by the component gate (`409`).
- **Copy:** "Executive Admin Control Center", "ENTERPRISE OPS" (`491-493`).

**10/10 spec:** rebuilt on `src/ui` primitives under PLAN-5 (screens and RBAC there). Design rules for it:
- dense tables (13 px, 36 px rows);
- URL-held tabs;
- every write behind a confirm dialog that states the before and after value and requires a reason;
- errors render an `ErrorState`, never fallback data.

---

## 3. Cross-cutting UX problems, ranked by conversion impact (free read → paid credits)

| # | Problem | Evidence | Fix (PLAN-3 task) |
|---|---|---|---|
| 1 | Free offer invisible; "Check a tender free" promise false | `Landing.jsx:162,169,296`; `config.py:127` | Copy fix + Readiness step (A7, B4) |
| 2 | First paid check runs on an empty profile | `SignIn.jsx:105`; `Paywall.jsx` no readiness check | ReadinessGate (B4) |
| 3 | Paid read hides the criteria; paywall has no teaser | `OverviewTab.jsx:43-121`; `EligibilityTab.jsx:58-64` | Brief + rules list + teaser (B3, B5) |
| 4 | 402 is a dead end | `AppShell.jsx:324` | Resume URL (A7) |
| 5 | No Go/No-Go surface; header not sticky; bid file upsold on NOT_ELIGIBLE | `tender.css:2-5`; `data/tender.js:72-74` | Decision bar (B2) |
| 6 | Proof is hard to check: modal raster PDF | `PdfSheet.jsx` | Workbench (B7-B10) |
| 7 | Paid jobs look frozen | `TenderPage.jsx:170`; `BidFileTab.jsx:81-84`; `AskTab.jsx:84` | SSE steps + streaming (B11-B13) |
| 8 | "cr" means credits next to "₹1.84 Cr" | `ui/index.jsx:50`; `costState.js:17-28`; `format.js:17` | Copy rule (A4) |
| 9 | Discovery forces payment to engage | `Find.jsx:244`; `Today.jsx:197` | Shortlist (C3) |
| 10 | Add-tender focus trap closes the dialog | `AppShell.jsx:210-213`; `ui/index.jsx:251-282` | A5 |
| 11 | Mobile breaks on money paths | `tender.css:137,155-157`; `ui.css:742-743`; `AppShell.jsx:52-57` | A10 |
| 12 | Trust overclaims ("Verified" tag, raw pages, fuzzy Ready) | `EligibilityTab.jsx:94`; `OverviewTab.jsx:63-68`; `DocumentsTab.jsx:8-26` | A12, B9 |
| 13 | One-click 25/60-credit charges from list rows | `Today.jsx:150`; `Tenders.jsx:135-137,174` | A11 |
| 14 | Bid file feels thin for 60 credits | `BidFileTab.jsx`; `hooks.js:155-157` | B-phase Bid pack mode (UI); content from PLAN-2 |
| 15 | Onboarding friction (one upload per click, no polling, lost edits) and deep-link CSS bug | `Documents.jsx:129-159`; `screens.css:3` | A6, A13 |

---

## 4. 10/10 visual and aesthetic design system

### 4.1 Direction

**"The official register, drawn by an engineer."** BidBharo's world is:
- NIT cover sheets with their key-details tables;
- rubber-stamped approvals;
- the tender register;
- the engineering drawing sheet with its grid and title block.

The aesthetic borrows that world's authority, not its dustiness:
- **Cool paper**, not cream. Warm cream with terracotta is the most common generated-design tell, and it reads "artisan", not "infrastructure".
- **Ashoka-navy ink** for action and brand.
- **Saffron reserved strictly for time** (deadlines, countdowns, "changed" dates).
- **Survey green and seal red** for verdicts.
- **A teal "signal"** that only ever means "the machine is working or has checked this".

Boldness is spent in **one place: the verdict stamp**. A tilted, inked plate presses in once when a verdict changes. Everything around it stays quiet:
- hairline rules;
- no decorative gradients on cards;
- no entrance animations on sections;
- no all-caps eyebrow labels.

Hierarchy comes from type weight, width (Anek's width axis) and the drawing-sheet grid. Radius varies by object type, not one radius everywhere.

**Not this:** dark neon "AI" dashboards, glassy gradient cards everywhere, or grey enterprise tables with blue links.

### 4.2 Color tokens (`src/ui/tokens.css` v2)

Values marked ★ change from today's tokens (`src/ui/tokens.css:3-27, 67-91`).

| Token | Light | Dark | Role |
|---|---|---|---|
| `--canvas` | `#EEF1F6` | `#0B1222` | app background (e0) |
| `--paper` | `#FFFFFF` | `#121B30` | panels, cards (e1) |
| `--paper-2` | `#F7F9FC` | `#17213A` | table stripes, inset areas |
| `--paper-sunk` ★ new | `#E6EAF1` | `#0E1628` | PDF pane background, wells |
| `--ink` | `#13213F` | `#E6EBF5` | body text |
| `--ink-2` | `#4A5672` | `#A9B4CB` | secondary text |
| `--ink-3` ★ | `#5B6680` (was `#6E7991`) | `#7F8AA3` | hints, meta, placeholders |
| `--rule` | `#D9DEE8` | `#26324D` | hairlines |
| `--rule-strong` | `#B9C1D1` | `#3A4867` | input borders, separators |
| `--navy` | `#0E3A8A` | `#7FA6FF` | brand, primary action, links |
| `--navy-deep` | `#0A2A66` | `#A9C3FF` | pressed, hero base |
| `--navy-wash` | `#E7EEFB` | `#1A2A52` | selected row, locked plate |
| `--on-navy` | `#FFFFFF` | `#0B1222` | text on navy fills |
| `--saffron` | `#C94A06` | `#FF8A47` | time: deadlines, countdown, "changed" |
| `--saffron-ink` ★ new | `#A63C04` | `#FFB184` | saffron **text** at ≤ 14 px on wash |
| `--saffron-wash` | `#FDEEE4` | `#3A2214` | time badge background |
| `--pass` / `--pass-wash` | `#1C7C47` / `#E6F4EC` | `#5FD08F` / `#12301F` | met, eligible |
| `--fail` / `--fail-wash` | `#B42318` / `#FDECEA` | `#FF8A80` / `#3A1614` | blocking, not eligible |
| `--warn` / `--warn-wash` | `#9A5706` / `#FDF3E2` | `#F3B552` / `#33260F` | missing paper, check yourself |
| `--signal` ★ new | `#08707F` | `#4FC3D4` | AI working, citation verified |
| `--signal-wash` ★ new | `#E3F4F6` | `#0F2E35` | AI progress rows |
| `--mark` ★ new | `rgba(243,181,82,.42)` | `rgba(243,181,82,.30)` | PDF snippet highlight |
| `--on-status` ★ new | `#FFFFFF` | `#0B1222` | text and icons on solid pass/fail/warn/saffron fills; replaces the hardcoded `#fff` at `tender.css:141,187`, `screens.css:47,138`, `shell.css:169`, `ui.css:626,627,676,680` |

**Usage rules:**
1. Saffron means time and nothing else (`UX_SPEC.md:200`). The bell dot becomes `--fail` for overdue items and `--navy` otherwise.
2. Signal teal appears only on AI progress and "verified" marks.
3. The verdict stamp is the only element that uses status colors at full saturation over a large area.
4. Never put white text on dark-mode status fills; use `--on-status`.

**Contrast (WCAG 2.1, computed from the hex values above; AA body needs ≥ 4.5:1):**

| Pair | Light | Dark |
|---|---|---|
| `--ink` on `--paper` | 15.9 | 14.4 |
| `--ink-2` on `--paper` / `--canvas` | 7.3 / 6.5 | — |
| `--ink-3` on `--paper` / `--canvas` | 5.7 / 5.1 (was 4.37 / 3.86, fail) | 4.96 / 5.4 |
| `--navy` on `--paper` | 10.6 | 7.2 |
| `--navy` on `--navy-wash` | 9.1 | — |
| `--on-navy` on `--navy` | 10.6 | — |
| `--saffron` on `--paper` | 4.7 | 7.3 |
| `--saffron-ink` on `--saffron-wash` | 5.7 (was 4.15 with `--saffron`, fail) | — |
| `--pass` on `--pass-wash` | 4.6 | — |
| `--fail` on `--fail-wash` | 5.8 | — |
| `--warn` on `--warn-wash` | 5.1 | — |
| `--signal` on `--paper` / `--signal-wash` | 5.8 / 5.1 | — |
| `--on-status` (dark `#0B1222`) on `--pass` dark | — | 9.8 (was 1.93 with `#fff`, fail) |

PLAN-3 Task A2 adds `src/lib/contrast.js` and a test that parses `tokens.css` and asserts every listed pair is ≥ 4.5, so a token edit can never regress AA again.

### 4.3 Gradients (restrained; exactly four, each with one job)

```css
:root {
  /* Hero and marketing headers only: navy depth + one cool light source + drawing-sheet grid */
  --grad-hero:
    linear-gradient(rgba(255,255,255,.05) 1px, transparent 1px) 0 0 / 32px 32px,
    linear-gradient(90deg, rgba(255,255,255,.05) 1px, transparent 1px) 0 0 / 32px 32px,
    radial-gradient(120% 80% at 85% 0%, rgba(127,166,255,.22) 0%, rgba(127,166,255,0) 60%),
    linear-gradient(180deg, #0A2A66 0%, #0E3A8A 70%, #123F93 100%);

  /* Primary CTA only (one per view). Flat in dark mode. */
  --grad-cta:       linear-gradient(180deg, #1747A0 0%, #0E3A8A 100%);
  --grad-cta-hover: linear-gradient(180deg, #1A50B3 0%, #0F3F97 100%);
  --cta-inset:      inset 0 1px 0 rgba(255,255,255,.14);

  /* AI verdict card: a 72px status wash bleeding into paper. Applied by verdict class. */
  --grad-verdict-pass:   linear-gradient(180deg, var(--pass-wash) 0, var(--paper) 72px);
  --grad-verdict-fail:   linear-gradient(180deg, var(--fail-wash) 0, var(--paper) 72px);
  --grad-verdict-warn:   linear-gradient(180deg, var(--warn-wash) 0, var(--paper) 72px);
  --grad-verdict-locked: linear-gradient(180deg, var(--navy-wash) 0, var(--paper) 72px);

  /* Readiness / progress fill: navy to pass, clipped by width. Track is --paper-2 with --rule border. */
  --grad-readiness: linear-gradient(90deg, var(--navy) 0%, var(--pass) 100%);

  /* AI-working shimmer (skeletons only) */
  --grad-signal-sweep: linear-gradient(90deg, transparent 0, rgba(8,112,127,.14) 50%, transparent 100%);
}
[data-theme="dark"] {
  --grad-cta: none;            /* flat --navy fill; gradients on dark read as glow */
  --grad-cta-hover: none;
  --grad-signal-sweep: linear-gradient(90deg, transparent 0, rgba(79,195,212,.16) 50%, transparent 100%);
}
```

**Banned:**
- gradients on ordinary cards, tables, the sidebar or buttons other than the single primary CTA;
- gradient text;
- multi-hue "AI" gradients.

### 4.4 Surface, elevation and border hierarchy

| Level | Token | Light | Dark | Used for |
|---|---|---|---|---|
| e0 | — | `--canvas`, no border | same | page background |
| e1 | `--e1` | `--paper` + `0 0 0 1px var(--rule)` (border, no shadow) | `--paper` + `inset 0 1px 0 rgba(255,255,255,.04)`, 1 px `--rule` | panels, cards, tables |
| e1-sunk | — | `--paper-sunk`, inset `0 1px 2px rgba(10,26,60,.06)` | `--paper-sunk` | PDF pane, code-like wells |
| e2 | `--e2` | `0 1px 2px rgba(10,26,60,.06), 0 6px 16px -6px rgba(10,26,60,.16)` | `0 1px 2px rgba(0,0,0,.5), 0 8px 20px -8px rgba(0,0,0,.6)` | sticky Decision bar, popovers, dragged board card |
| e3 | `--shadow-overlay` (existing) | `0 18px 48px -12px rgba(10,26,60,.28), 0 2px 6px rgba(10,26,60,.08)` | existing dark | dialogs, sheets |

**Glass:** used once. The Decision bar, when scrolled under, gets:

```css
background: color-mix(in srgb, var(--paper) 86%, transparent);
backdrop-filter: saturate(1.4) blur(10px);
```

with a solid `--paper` fallback under `@supports not (backdrop-filter: blur(1px))`.

**Radii by object type:**

| Token | Value | Used for |
|---|---|---|
| `--r-xs` | 4 px | chips, tags, the stamp, page chips |
| `--r-sm` | 6 px | buttons, inputs |
| `--r-md` | 10 px | panels, cards |
| `--r-lg` | 14 px | dialogs, sheets, Decision bar |
| `--r-pill` | 999 px | credits pill, filter chips, counts |

### 4.5 Typography

**Pairing:** keep the current direction, complete it, and add Devanagari and mono.

| Role | Family | Why |
|---|---|---|
| Display (H1–H3, verdict stamp, big money) | **Anek Latin** (variable: `wdth` 75–100, `wght` 500–800) + **Anek Devanagari** for Hindi | Ek Type's Indian multi-script family. The width axis gives condensed, authoritative headings like a stencil or rubber stamp, and shared metrics across scripts mean Hindi headings don't jump. |
| UI and body | **IBM Plex Sans** 400/500/600 + **IBM Plex Sans Devanagari** 400/600 | Designed as a pair; legible at 13–15 px; true tabular figures. |
| Numbers and references | **IBM Plex Mono** 400/500 | ₹ amounts in tables, Cr/L short money, clause refs (`Cl. 3.2.1`), tender reference numbers, BOQ item codes. It is declared today (`tokens.css:29-31`) but **not loaded** (`index.html:30` loads only Anek Latin and Plex Sans). |

**Loading (self-hosted; removes the Google Fonts request from `index.html:30`):**

```
npm i @fontsource-variable/anek-latin @fontsource-variable/anek-devanagari \
      @fontsource/ibm-plex-sans @fontsource/ibm-plex-sans-devanagari @fontsource/ibm-plex-mono
```

- **Verify every package name with `npm view <name> version` before installing** (PLAN-3 Task A3).
- Import the needed weights only, in `src/main.jsx`. Fontsource emits per-script `unicode-range` faces, so Devanagari files download only when Devanagari text renders.
- Preload the Plex Sans 400 latin woff2 in `index.html`.
- Use `font-display: swap` (the fontsource default).

```css
--font-display: 'Anek Latin Variable', 'Anek Devanagari Variable', 'IBM Plex Sans', system-ui, sans-serif;
--font-ui:      'IBM Plex Sans', 'IBM Plex Sans Devanagari', system-ui, -apple-system, 'Segoe UI', sans-serif;
--font-num:     'IBM Plex Mono', 'IBM Plex Sans', ui-monospace, monospace;
```

**Number rules:**
- Every `formatINR`/`formatINRShort` output renders inside `<Money>` (class `money`): `font-family: var(--font-num); font-variant-numeric: tabular-nums; white-space: nowrap`.
- Table numeric columns are right-aligned (the `Table` primitive's `numeric` column flag).
- About 20 call sites miss this today (e.g. `Find.jsx:220, 267-279`, `EligibilityTab.jsx:186-189`).
- Use Indian grouping (`₹2,50,000`).
- Short money is `₹4.85 Cr` / `₹48.5 L`.
- **Credits are always spelled "credits", never "cr" or "Cr"** (`UX_SPEC.md:186`). Today's "25 cr" (`src/ui/index.jsx:50`, `src/lib/costState.js:17,25,28`) sits beside "₹1.84 Cr" and invites a lakh-crore misread.

**Type scale** (base 15 px, ratio ≈ 1.2; existing tokens kept, raw sizes removed):

| Token | Size / line-height | Font | Use |
|---|---|---|---|
| `--t-xs` | 13 px / 18 | UI | meta, chips. Minimum size anywhere. Raw 10/11 px at `shell.css:155,170`, `screens.css:138` are removed. |
| `--t-sm` | 14 px / 20 | UI | table cells, secondary |
| `--t-md` | 15 px / 23 | UI | body |
| `--t-lg` | 18 px / 26 | UI 600 | panel titles |
| `--t-xl` | 21.6 px / 28 | Display 650, `wdth` 87.5 | section headings |
| `--t-2xl` | 26 px / 32 | Display 650, `wdth` 87.5 | page titles |
| `--t-3xl` | 31 px / 36 | Display 700, `wdth` 80 | Brief money figures |
| `--t-4xl` | 37 px / 42 | Display 700, `wdth` 80 | marketing H2 |
| `--t-hero` | clamp(2.25rem, 1.4rem + 3.2vw, 3.6rem) / 1.05 | Display 750, `wdth` 75 | Landing H1 only |
| `--t-stamp` ★ new | 15 px, `letter-spacing:.06em` | Display 800, `wdth` 75 | verdict stamp text (the only uppercase text in the product) |

**Additional type rules:**
- Body line length ≤ 72ch (`.prose{max-width:72ch}`).
- Sentence case everywhere.
- No all-caps labels except the stamp.
- No eyebrow labels above headings.

### 4.6 Spacing and layout rhythm

- **4 px base** (existing `--s-1`…`--s-12`), plus `--s-16: 64px` for marketing sections.
- **Density modes:**
  - Comfortable (default): 44 px rows, 16 px panel padding.
  - Compact (Pipeline list, Admin, BOQ): 36 px rows, 12 px padding.
  - Toggled per table via `<Table density="compact">`.
- **Layout tokens** (new):
  - `--tabbar-h: 56px`
  - `--decisionbar-h: 72px`
  - `--pane-min: 420px`
  - `--bp-md: 767px`
  - `--bp-lg: 1023px`
  - `--bp-xl: 1279px`
- Breakpoints live as tokens and as a JS mirror in `src/lib/breakpoints.js`, and are used by `public.css` too.
- **z-index scale tokens:**

  | Token | Value |
  |---|---|
  | `--z-sticky` | 30 |
  | `--z-menu` | 40 |
  | `--z-overlay` | 50 |
  | `--z-toast` | 60 |
  | `--z-skip` | 100 |

- **Touch targets ≥ 40 px** (`UX_SPEC.md:234`):
  - `.icon-btn` goes from 36 to 40 px (`ui.css:170-177`).
  - `.btn-sm` gets a 40 px hit area via `::after` inset (`ui.css:140`).
  - `.page-chip` gets a 40 px hit area (`tender.css:61-74`).

### 4.7 Motion

**Tokens:**

```css
--dur-1: 90ms;   /* press feedback */
--dur-2: 140ms;  /* hover, toggles, fades */
--dur-3: 200ms;  /* menus, sheets, toasts */
--dur-4: 320ms;  /* stage advance, panel resize settle, credit tick */
--dur-5: 480ms;  /* stamp press, citation reveal */
--ease-out:   cubic-bezier(.2,.7,.2,1);    /* existing --ease, renamed; alias kept */
--ease-inout: cubic-bezier(.65,0,.35,1);
--ease-press: cubic-bezier(.34,1.56,.64,1); /* slight overshoot, stamp only */
```

**Named animations.** Each answers a user action or an AI state change. None plays on plain page load, except one stamp on Landing.

| Name | What | Spec |
|---|---|---|
| `bb-stamp-press` | verdict appears or changes | `opacity 0→1; transform: scale(1.18) rotate(-4deg) → scale(.98) rotate(-2deg) → scale(1) rotate(-2deg)`; `--dur-5` `--ease-press`; once per verdict id (keyed by `checked_at`) |
| `bb-stage-advance` | a stage completes | connector `transform: scaleX(0→1)` `--dur-4` `--ease-inout`, then node check `scale(.6→1)` `--dur-2` |
| `bb-stream-step` | SSE step running/done | running: 8 px `--signal` dot pulses `opacity .4↔1` 1.2 s; done: check icon stroke draws (`stroke-dashoffset 16→0`) `--dur-3`; partial facts fade in `opacity` only, `--dur-2` (no slide) |
| `bb-ai-sweep` | AI-working skeleton | `background: var(--grad-signal-sweep)` `background-size:200% 100%`, `background-position` −100%→100%, 1.6 s linear infinite |
| `bb-cite-reveal` | row → PDF highlight | the text-layer span gets `background-image: linear-gradient(var(--mark),var(--mark))` `background-size 0% 100% → 100% 100%` `--dur-5` `--ease-out`, after `scrollIntoView({block:'center', behavior:'smooth'})` |
| `bb-row-flash` | PDF page → rows sync | row `background-color: var(--navy-wash) → transparent` 900 ms `--ease-out` |
| `bb-credit-tick` | balance changes | number interpolates over `--dur-4`; tabular figures prevent width jitter; `aria-live="polite"` announces the final value only |
| `bb-press` | buttons | `transform: translateY(1px)` `--dur-1` on `:active` |
| `bb-toast-in` | toasts | `opacity 0→1, translateY(8px→0)` `--dur-3` |

**Reduced motion** (`prefers-reduced-motion: reduce`, extending `ui.css:749-757`):
- every transform animation becomes `opacity` only at `--dur-1`;
- pulses and sweeps become static;
- the stamp appears without scale;
- smooth scroll becomes `auto`.

### 4.8 Component inventory deltas (`src/ui/index.jsx`)

**Add:**
- `Input`, `Select`, `Textarea`, `Checkbox` (wrapping `Field`);
- `Table` (sticky header, `numeric` columns, `density`, sort);
- `Progress` (determinate and indeterminate, `aria-valuenow`);
- `SplitPane` (resizable, `role="separator"`, keyboard resize);
- `Segmented` (mobile pane switch);
- `Tooltip`;
- `Popover` (non-modal);
- `StepList` (streamed steps; replaces `Steps`);
- `Money` (`short` prop actually works; today it is a no-op, `index.jsx:172`);
- `Plate` (the locked or verdict plate behind the stamp).

**Fix:** `useOverlay` keeps `onClose` in a ref so the trap runs only when `open` changes (`index.jsx:251-282`).

**Retire:**
- legacy admin aliases (`tokens.css:97-123`) after the PLAN-5 admin rebuild;
- unused deps `recharts` and `framer-motion` (imported nowhere);
- about 1.2 MB of unreferenced public images.

---

## 5. Frontend architecture and performance notes

- **Bundle** (scratch build): entry 294 KB / 90 KB gz; shared `x-*` chunk 70 KB / 23 KB gz; Admin 65 KB / 13 KB gz; TenderPage 43 KB / 13 KB gz. All routes are lazy (`App.jsx:10-25`). Landing first load is about 120 KB gz JS. The shared chunk drags `api.js` and `razorpay.js` into public pages.
  - **Target:** keep `razorpay.js` out of public chunks via dynamic `import()` at checkout.
  - **pdf.js budget:** `pdfjs-dist` adds about 300 KB gz plus a worker. It must load only in the Workbench chunk, with the worker via `new URL('pdfjs-dist/build/pdf.worker.min.mjs', import.meta.url)`.
- **Query defaults:** `refetchOnWindowFocus:false` (`App.jsx:27-34`) leaves balances stale after returning from the Razorpay tab or email. Enable it for `credits`, `tender` and `notifications` only.
- **Polling:**
  - the tender list every 5 s on every screen because the shell mounts it (`hooks.js:36`);
  - tender detail every 4 s (`45`);
  - company docs never.
  - **Target:** SSE for the active tender; list polling only while the Pipeline is visible; 2 s polling for company document analysis.
- **Mutation state is component-local** (`TenderBits.jsx:127`, `EligibilityTab.jsx:45`), so navigating mid-run shows the paywall again. Use `mutationKey: ['run', tenderId, stage]` and `useMutationState` to read pending state anywhere.
- **Auth token in localStorage** (`api.js:43-64`) conflicts with `UX_SPEC.md:23`. Moving it to an httpOnly cookie is a backend change, tracked in PLAN-5 security; it is not done in PLAN-3.
- **Dead code:** `usePreBidQueries` (`hooks.js:159-161`) is revived by PLAN-2; `subscribeTenderStatus` (`api.js:563-600`) is replaced by `useTenderEvents`.

---

## 6. Ratings: today → after PLAN-3

| Screen | Today | After |
|---|---|---|
| App shell | 6 | 9 |
| Landing | 7 | 9 |
| Pricing | 6 | 9 |
| Try | 7 | 9 |
| Sign in / onboarding | 8 | 9 |
| Today | 7 | 9 |
| Find | 7 | 9 |
| Pipeline (My tenders) | 6 | 9 |
| Tender shell → Workbench | 6 | 10 |
| Overview → Go/No-Go Brief | 7 | 10 |
| Eligibility → Checklist | 8 | 10 |
| Documents | 5 | 9 |
| BOQ | 6 | 9 (needs PLAN-2 analyzer) |
| Changes | 6 | 9 |
| Bid file → Bid pack | 5 | 9 (needs PLAN-2 content) |
| Ask | 5 | 9 |
| Company | 8 | 9 |
| EMD and guarantees | 7 | 9 |
| Billing | 7 | 9 |
| Settings | 7 | 8 (Hindi / WhatsApp later) |
| Admin | 4 | 8 (PLAN-5) |
| **Overall frontend** | **6.5** | **9** |
