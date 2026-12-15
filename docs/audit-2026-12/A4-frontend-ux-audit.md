# BidBharo Frontend Audit (React 19 + Vite 8)

Date: 2026-12-15 · Scope: `src/` (≈30.5k LOC, of which ≈9.8k dead), `index.html`, `vite.config.js`, `package.json`, `public/`, deploy configs. Read-only; `npm run build` wrote `dist/` (git-ignored, not committed). `PublicSiteChrome.jsx` uncommitted diff = trailing blank line only.

**Overall: 4/10.** Good bones (clear stage model, real citations, server-verified Razorpay, safe markdown renderer), undermined by: live crash bugs, client-authoritative billing, fabricated data shown as the user's own (legal risk in bid forms), filename-based document rejection, near-zero accessibility, no code-splitting, no SEO, no i18n, and ~10k LOC of dead code.

## 0. Top issues (ranked)
| # | Sev | Issue | Where |
|---|---|---|---|
| 1 | P0 security | Admin by email allowlist (incl. 3rd-party domains) + password `/register` issues token without email verification -> first registrant of an unclaimed allowlisted address gets admin API | `backend/app/core/config.py:129`, `backend/app/core/security.py:143-157`, `backend/app/api/auth.py:202`; mirrored client list `AppShell.jsx:66-71`, `Admin.jsx:28-33` |
| 2 | P0 crash | `CorrigendumDiffModal` references 4 undefined vars -> whole-app ErrorBoundary on open (button + auto-open after corrigendum upload) | `CorrigendumDiffModal.jsx:136-187`; triggers `BOQCorrigendaTab.jsx:215`, `Workspace.jsx:418` |
| 3 | P0 broken flow | First-run upload dead: `/workspace` with no tender returns `WorkspaceEmptyState` early; `TenderIntakeScopeModal` only rendered in the other branch | `Workspace.jsx:314-318, 689-705, 845` |
| 4 | P0 crash | `refreshBackendTender` used but not destructured -> ReferenceError in SSE-failure recovery | `Workspace.jsx:28-43, 437` |
| 5 | P0 legal | Fabricated turnover/work orders/machinery/CA firm/GSTIN placed under the user's company in copy-ready bid forms; vault writes 3-yr avg as 3 identical yearly turnovers | `StandardFormsModal.jsx:76-158`, `DocumentPreviewModal.jsx:30-32,83,134,144`, `JVCalculatorModal.jsx:27-44`, `CompanyVault.jsx:217-224` |
| 6 | P0 data | Filename heuristic rejects real tenders (`includes('pan')` hits "Panchayat", "Company", "Expansion"); developer's real name hardcoded as Aadhaar subject | `BidKaroStoreContext.jsx:425-456, 477, 490` |
| 7 | P0 billing | Client-authoritative credits: stage advanced locally before/irrespective of server; RAG charged twice (backend + `deductCredits`); intake descriptions mapped to wrong server stages; Stage-3 DOCX compile ungated | `BidKaroStoreContext.jsx:590-703, 720-751`; `Workspace.jsx:343-366, 506`; `BidPackageCompilerTab.jsx:315` |
| 8 | P1 | 402/422 errors become `"[object Object]"` (detail object/array) with no `err.status`; out-of-credits never detected -> canned fake answer billed 1 credit, badged "Gemini Grounded" | `api.js:96-101`; `Workspace.jsx:538-568`; `WorkspaceChatStream.jsx:450` |
| 9 | P1 trust | Fake/hardcoded metrics presented as real: "Vault: 92% Match", landing stats/testimonials, "Portal Live Monitored", fake page scan on image error, static all-green checklists, "Zero risks detected" on failed extraction | `AppShell.jsx:593`; `LandingPage.jsx:491-495,675-680,1475-1533`; `BOQCorrigendaTab.jsx:397`; `DocumentProofTab.jsx:642-770`; `EligibilityTelemetryTab.jsx:649-670`; `WorkspaceChatStream.jsx:286,345` |
| 10 | P1 UX | "Cr" used for credits (131x) beside ₹ crore values — Indian users read "-40 Cr" as ₹40 crore | `AppShell.jsx:119,640`, `WorkspaceTopBar.jsx:189`, `LandingPage.jsx:1320-1328`, store ledger |
| 11 | P1 security | JWT in `localStorage`, no CSP; SSE + page images unauthenticated (`get_optional_user`, no tenant check) -> cross-tenant page/progress exposure by UUID | `api.js:7-27,494-545`; `backend/app/api/tenders.py:410-440,500-522`; `nginx.conf:27-30`, `vercel.json` |
| 12 | P1 | Contact form submits nowhere (lead silently lost); no refund/cancellation policy (Razorpay activation), thin DPDP privacy; pre-ticked marketing consent | `PublicPages.jsx:220-224, 491-555`; `Auth.jsx:49`; `Settings.jsx:51-55` |
| 13 | P1 perf | No code-splitting: single 1,003.95 kB JS (267.59 kB gz); ~1.2 MB unused public assets; spinners never animate (keyframes only in unimported CSS) | `App.jsx:8-22`; `public/`; `styles/global.css:1258-1261` |
| 14 | P1 a11y | 12 aria attrs app-wide, 4/84 labels linked, 0 `:focus-visible`, 26 `outline:none`, clickable divs everywhere, no modal focus-trap/Esc, keyboard can't upload in `/try` | app-wide; `GuestTrial.jsx:318-344` |
| 15 | P1 privacy | Onboarding state in unscoped `localStorage` survives logout -> user B inherits/syncs user A's GSTIN/turnover on shared PCs; wizard non-dismissible | `OnboardingWizard.jsx:148-159, 845-867` |

Also: AuthContext logs users out on any network/5xx error (`AuthContext.jsx:25-28`); vault form wiped after any upload (`CompanyVault.jsx:139-170`); free users labelled "Growth Pack · Active Subscription" (`Settings.jsx:121`, store default `:202`); payment errors styled as success (`Settings.jsx:198-215`); no GSTIN/PAN validation; GST invoice uses placeholder seller GSTIN and always CGST+SGST (`backend/app/api/plans.py:944-958`).

## Ratings table
| Area / file | Rating |
|---|---|
| `pages/LandingPage.jsx` | 4 |
| `components/layout/PublicSiteChrome.jsx` | 6 |
| `pages/PublicPages.jsx` (Solutions/Blog/Contact/Privacy/Terms) | 3 |
| `components/solutions/SolutionsWorkflowSection.jsx` | 6 |
| `pages/GuestTrial.jsx` | 4 |
| `pages/Auth.jsx` | 5 |
| `components/onboarding/OnboardingWizard.jsx` | 4 |
| `components/layout/AppShell.jsx` | 5 |
| `components/auth/ProtectedRoute.jsx` | 6 |
| `pages/Workspace.jsx` | 3 |
| `workspace/WorkspaceEmptyState.jsx` | 4 |
| `workspace/WorkspaceTopBar.jsx` | 5 |
| `workspace/WorkspaceChatStream.jsx` | 4 |
| `workspace/WorkspaceRightCanvas.jsx` | 5 |
| `workspace/TenderSummaryTab.jsx` | 5 |
| `workspace/EligibilityTelemetryTab.jsx` | 4 |
| `workspace/DocumentProofTab.jsx` | 4 |
| `workspace/BOQCorrigendaTab.jsx` | 5 |
| `workspace/BidPackageCompilerTab.jsx` | 5 |
| `workspace/GeminiThinkingBlock.jsx` | 2 |
| `workspace/CopilotMarkdown.jsx` | 6 |
| `modals/TenderIntakeScopeModal.jsx` | 6 |
| `modals/DocumentPreviewModal.jsx` | 4 |
| `modals/CorrigendumDiffModal.jsx` | 1 |
| `modals/TwoLayerAuditModal.jsx` | 6 |
| `modals/EnvelopeLeakAuditModal.jsx` | 2 |
| `modals/JVCalculatorModal.jsx` | 4 |
| `modals/StandardFormsModal.jsx` | 2 |
| `modals/VaultQuickModal.jsx` | 4 |
| `pages/Dashboard.jsx` | 5 |
| `pages/CompanyVault.jsx` | 5 |
| `pages/Settings.jsx` | 4 |
| `services/razorpay.js` | 8 |
| `modals/CreditTopUpModal.jsx` | 6 |
| `modals/PaymentSuccessModal.jsx` | 4 |
| `pages/Admin.jsx` | 4 |
| `components/admin/*` | 5 |
| `common/EmptyState` / `PageHeader` / `GlassCard` / `GlassBadge` | 7 / 7 / 6 / 7 |
| `brand/BidKaroLogo.jsx` | 6 |
| `context/BidKaroStoreContext.jsx` | 3 |
| `context/AuthContext.jsx` | 5 |
| `context/ThemeContext.jsx` | 6 |
| `services/api.js` | 4 |
| Dead: `TenderDiscovery`, `archive/*`, `TenderWorkspaceHeader` (1), `GeminiGlowBackground`, `Toast` | n/a |

## 1. Route map & user journey

### 1.1 Routes (`src/App.jsx:81-134`)
| Path | Guard | Renders | Notes |
|---|---|---|---|
| `/` | public | `LandingPage` | eager import, 1818 LOC |
| `/solutions` `/blog` `/contact` `/privacy-policy` `/terms-and-conditions` | public | `PublicPages.jsx` exports | one file, 555 LOC; blog has no `/blog/:slug` |
| `/terms` | public | Navigate -> `/terms-and-conditions` | |
| `/faq` | public | Navigate -> `/#faqs` | hash not scrolled by router |
| `/try` | public | `GuestTrial` | anonymous trial |
| `/login` `/signup` | public | `Auth defaultMode=login/register` | no redirect if already logged in? (see §2) |
| `/register` | public | Navigate -> `/signup` | |
| `/*` | `ProtectedRoute` (auth only) + `AppShell` | nested `<Routes>` | unknown public URLs -> `/login` |
| `/workspace`, `/workspace/:tenderId` | auth | `Workspace` | `/app` -> `/workspace` |
| `/dashboard` | auth | `Dashboard` ("Tenders Pipeline") | `/tenders` -> `/dashboard` |
| `/vault` | auth | `CompanyVault` | `/profile` -> `/vault` |
| `/settings` | auth | `Settings` (plans, credits, ledger) | `/plans` -> `/settings` |
| `/admin` | auth only (no role guard) | `Admin` | nav item hidden via client role/email list (`AppShell.jsx:66-77`); backend enforces |
| `*` (inside shell) | auth | Navigate -> `/workspace` | no 404 |
| — | — | `TenderDiscovery` | **unrouted** (commit e24c70e) |
| — | — | `pages/archive/*` (23 files) | **unrouted, broken imports** |

Onboarding is not a route: `OnboardingWizard` overlay rendered by `AppShell.jsx:138-145` when `AuthContext.showOnboarding`.
Modals reachable globally from shell: `CreditTopUpModal` (`AppShell.jsx:656`), `VaultQuickModal` (`:659`).

### 1.2 Structural journey issues (cross-cutting)
- No public 404; typos land on login.
- Tabs inside workspace not in URL -> can't deep link / share "Eligibility" view; Back button leaves workspace.
- No "Home/Today" page: post-login default is `/workspace` (upload screen) even for users with 20 tenders; pipeline lives at `/dashboard` labelled "Tenders Pipeline" while route says dashboard and old route says tenders — three names for one thing.
- Discovery (the acquisition hook for MSMEs: "find tenders for me") is disconnected; users must already have an NIT PDF.
- Breadcrumb is static text from pathname (`AppShell.jsx:80-91`), not navigable.
- Page `<title>` never changes; browser tabs/history all read "BidBharo — AI Tender Documentation & Bid Intelligence".

### 1.3 End-to-end flow trace
1. **Visitor -> Landing (`/`)**. Hero CTA "Run Free Tender Audit" -> `/try` (`LandingPage.jsx:421,1156,1639`). Pricing CTAs -> bare `/signup`, plan intent lost (`:1311,1372,1424`). Header's only CTA is "Client Portal" -> `/login` (`PublicSiteChrome.jsx:156-176`) — no "Sign up"/"Start free". "Watch 2-Min Walkthrough" is an anchor, no video (`LandingPage.jsx:452-472`). Logged-in users still pushed to `/try`. Four different free-offer promises across funnel (`GuestTrial.jsx:273`, `LandingPage.jsx:182`, `Auth.jsx:758`, `backend/app/api/trial.py:156` "unlimited").
2. **Guest trial (`/try`)**. 1 PDF ≤25 MB, 1/24h per SHA-256(IP+UA) (`trial.py:23-35`). Quota status fetched but never shown (`GuestTrial.jsx:57-59`). Slot consumed **before** file validation (`trial.py:149` vs `163-175`) -> bad file burns the day; "Try Again"/"Audit Another Tender" then 429 = dead ends (`GuestTrial.jsx:640-662`). Fake 2s-interval progress (`:108-114`), no cancel/timeout. Result shows requirements with green ticks implying the user passes, with no company data (`:552-593`). Drop zone is a `div` + hidden input -> no keyboard upload (`:318-344`). Guest tender stored in `sessionStorage` only (`:121-129`) -> lost across tabs/devices.
3. **Signup/Login (`/signup`, `/login`)**. Google (popup token -> One-Tap fallback), email OTP, password + forgot/reset. Good account-state recovery cards (`Auth.jsx:610-775`). Bugs: redirect race — effect navigates to `/workspace` on `isAuthenticated` while `handlePostAuthSuccess` still awaits `migrateGuestSession` (`:90-116`), so trial tender hand-off flickers/skips; GSI callback captures stale `marketingOptIn` (`:132-179`); resend cooldown = OTP expiry ~300 s (`:197`); OTP input lacks `autoComplete="one-time-code"`/`inputMode="numeric"` (`:1174-1195`); "Trial NIT Saved" banner shows even when storage empty (`:82-86`); pre-ticked marketing consent (`:49`); Terms/Privacy unlinked (`:1445-1447`); "Corporate Work Email" alienates Gmail-using proprietors.
4. **Onboarding** (overlay from `AppShell.jsx:138-145`). Explorer 3 steps / Manager 4 steps. Non-dismissible until last step, covers the migrated tender; re-asks company name; asks to upload a tender again; navigates to `/dashboard` not the new tender (`OnboardingWizard.jsx:884`). Wrong bid-capacity tip and maps "Largest Single Project" into `maxTurnoverACr` (`:480,863`). Unscoped localStorage (`:148`). Errors swallowed (`:854-882`).
5. **Company Vault (`/vault`)**. Profile, financials, document checklist (15 types, AI extraction), projects, letterhead. No GSTIN/PAN validation; one doc per type; form wiped by upload refresh (`CompanyVault.jsx:139-170`); fabricated yearly turnovers (`:217-224`). Missing DSC, solvency certificate slot, EPF/ESIC, enlistment class.
6. **Upload tender (`/workspace`)**. First-run upload is dead (issue #3). From an open tender: intake scope modal with clear per-option cost (good) -> client deducts credits -> SSE progress via unauthenticated `EventSource` -> on SSE drop, 4×1.5 s polling, then a **client-only fake tender** (`Workspace.jsx:425-480`). Unsubscribe ignored -> navigates user back after they leave (`:369,415`). File-type lists inconsistent (`.zip` vs `.doc`) and no client size check.
7. **Workspace tabs**. Summary (made-up defaults: EMD 0 -> "NIL / Exempt", PBG 5%, 120 d validity), Eligibility (hardcoded 50% turnover rule, static green checklist), Document proof (real 150-DPI page + highlight — the best feature; but fake page on error and guessed highlight boxes), BOQ/Corrigenda (read-only BOQ, corrigendum diff crashes), Bid package compiler (ungated by stage, "Downloaded" on failure), Chat copilot (non-streaming, no stop, real citations, double charge, canned fallback). Tabs not in URL.
8. **Payments/credits**. Top-up from shell pill or Settings. Server resolves price from `plan_id` and verifies HMAC + amount (`razorpay.js:162,267-272`; `plans.py:592-597,759`) — solid. Gaps: no "incl. 18% GST", buyer GSTIN not confirmed, IGST never used, placeholder seller GSTIN, 90-day expiry not disclosed at purchase, success modal shows fake defaults (`PaymentSuccessModal.jsx:20-25`), "View invoice" re-renders today's balance instead of fetching the server invoice.
9. **Settings (`/settings`)**. Plans, ledger, invoices, theme, email prefs. Free user shown as "Growth Pack · Active Subscription · Verified"; errors styled green; three divergent plan feature lists.
10. **Admin (`/admin`)**. Component-level 403 card for non-admins but `fetchMetrics` fires first and fills fake metrics on 403 (`Admin.jsx:129-162,325-327`). Economics/Governance settings are persisted but read by nothing in the backend (placebo, incl. "Maintenance Mode"). Search refetches per keystroke.

### 1.4 First-time Indian MSME bidder comprehension
- Unexplained terms across app: NIT, EMD, PBG/BG/FDR, PQ, BOQ, corrigendum, L1, JV, GCC/SCC, PVC, MII, GFR 170, DLP, UDIN, SFMS, Cover 1/2 / two-envelope, "2AN−B", "3/2/1 rule", "Bid capacity", "Peak turnover A", "Commitments B". Only GeM/CPPP/IREPS expanded once (`LandingPage.jsx:175`). No glossary, no tooltips, no Hindi.
- Domain inaccuracies a bidder could act on: MSE EMD exemption claimed for a ₹142.8 Cr works EPC (`LandingPage.jsx:86,610,837`) — MSE policy generally covers goods/services, not works; "MSME Registered (GFR 170 Exemption)" (`CompanyVault.jsx:729`); bid-capacity formula differs between Dashboard (`:94-96`, N=2), Vault (`:348-351`, N=1) and Onboarding tip (`:480`); WPI attributed to RBI (`LandingPage.jsx:87`). Needs a domain-expert pass.
- Copy register is enterprise/military ("Executive Admin Control Center", "Telemetry", "Statutory Procurement Audit Suite", "Obsidian Dark") — intimidating for a 5-person civil contractor. Use plain verbs: "Check if I can bid", "What documents do I need", "Make my bid file".
- Missing reassurance: what happens to my documents, who sees them, how much will this cost before I click.

## 2. Per-page / component audit

Format: **Purpose · Works · Broken/weak · a11y/mobile · Fixes**. Ratings in the table above.

### 2.1 Public & funnel

**`pages/LandingPage.jsx` (1818 LOC) — 4/10**
- Purpose: hero, capabilities, 3-sample demo, 5-step workflow, pricing, testimonials, FAQ, newsletter.
- Works: clear hero CTA; fluid `clamp()` type; real newsletter API with states (`:235-253`); `/#faqs` hash scroll (`:210-217`); real `<h1>` (`:355`).
- Broken: unverifiable stats "₹12,400 Cr+ Analyzed / 99.4% Accuracy / 60s" + "0% Disqualification Margin" (`:491-495,675-680`); likely fabricated testimonials (`:1475-1533`, also `Auth.jsx:543-557` under comment "Real Contractor Quote"); sample tenders with realistic ref nos. labelled "Live"/"active" (`:53-158,1054-1057`); hero shows "0 Disqualifiers" directly under a red fail row (`:623-658`); dead walkthrough button (`:452-472`); pricing "(15 Cr)" = credits (`:1320-1328`); duplicate `padding` key (`:670/672`); `flexShrink` passed as SVG prop (`:1255`); ~17 unused imports; inconsistent speed claims (60 s / 4.2 s / 15 s / 10 min). ICP mismatch: ₹34-142 Cr EPC examples with ₹182 Cr turnover — not an MSME.
- a11y/mobile: FAQ rows `div onClick` (`:1558-1567`); newsletter input unlabelled (`:1746-1762`); no `<main>`; grids `minmax(320px,1fr)` overflow at 360 px, hidden by `overflowX:hidden` -> clipped content (`:309,771,852,931`); infinite float + blur, no reduced-motion.
- Fixes: remove/label stats & testimonials; "Sample" badges; fix EMD claim; `credits`; `?plan=`; FAQ `<details>`; `minmax(min(320px,100%),1fr)`; reduced-motion gate; logged-in CTA -> `/workspace`.

**`components/layout/PublicSiteChrome.jsx` — 6/10**
- Works: sticky header, `aria-current`, `aria-expanded` mobile toggle (`:184-186`), footer disclaimer.
- Weak: nav items are `<button onClick={navigate}>` not `<Link>` (`:99-115,221-240,320-336`) -> not crawlable, no open-in-new-tab; no Sign-up CTA; "Client Portal" jargon; mobile menu no Esc/outside-click/focus move; no legal entity/address/GSTIN/grievance officer; `support@` not `mailto:`.

**`pages/PublicPages.jsx` — 3/10**
- Works: shared shell with `<main>`; Contact form has proper `htmlFor`/`id` (`:355-399`) — best form in app.
- Broken: **Contact submit only `setSubmitted(true)`** (`:220-224`); Blog = 3 hardcoded accordions, no `/blog/:slug`, no dates (`:56-212`); Solutions has no `<h1>`; Privacy 5 paragraphs, missing DPDP essentials (fiduciary, grievance officer, retention, sub-processors: LLM/Razorpay/Brevo/Google) (`:491-522`); Terms lacks refund/cancellation/liability/jurisdiction (`:524-555`) — Razorpay activation requires refund policy; orange chip text ~3.7:1 contrast (`:147`).

**`components/solutions/SolutionsWorkflowSection.jsx` — 6/10**
- Works: plainest MSME-friendly copy (`:71-137`); required-docs matrix (`:21-69`); `role="note"` disclaimer.
- Weak: tablist without tabpanel/arrow keys (`:192-210`); `<article onClick>` (`:289`); `borderColor` given a shorthand string (`:293`); 6-verb tagline vs 5 steps (`:529`); contrast fails (`#013D8D` on dark ≈1.9:1, `#00A9F3` on light ≈2.6:1); missing DSC Class-3, enlistment class, solvency cert, EPF/ESIC; "Incorporation Certificate" irrelevant to proprietors.

**`pages/GuestTrial.jsx` — 4/10** — see flow trace §1.3 step 2. Additional: MIME check rejects PDFs reported as `''`/`application/x-pdf` (`:78`); `submitGuestTrial` ignores `VITE_API_URL` (`api.js:780`); header overflows at 360 px (`:169-243`); remove-file X and theme toggle unlabelled; no `aria-live`. Positive: focused single-task page, distinct exhausted/error states.

**`pages/Auth.jsx` (1454 LOC) — 5/10** — see §1.3 step 3. Additional: no `htmlFor`/`autoComplete` on any field (`:959-1338`) -> password managers break; errors lack `role="alert"` (`:777-815`); OTP sign-up company optional vs password sign-up required; login<->signup toggle doesn't change URL; registration button says "Signing In..." (`:1393`); Google client ID hardcoded twice (`:135,240`); dead `gstin` state (`:47`); fixed Back/Theme buttons overlap on short screens.

**`components/onboarding/OnboardingWizard.jsx` (1006 LOC) — 4/10** — see §1.3 step 4. Additional: business-type select shows option[0] while value stays `''` (`:389`); `completeOnboarding` called twice (wizard + AppShell); light theme broken by hardcoded `rgba(255,255,255,…)` (`:222,548,720-728,787`); no dialog semantics; `X`/`SkipForward` imported unused — the skip was clearly intended.

### 2.2 App shell

**`components/layout/AppShell.jsx` (664 LOC) — 5/10**
- Purpose: left rail (nav, active tenders, upload CTA, theme, org card), top bar (breadcrumb, daily pass, vault health, plan, credits), onboarding overlay, global top-up/vault modals.
- Works: mobile drawer + backdrop at ≤960 px (`index.css:1083-1130`); scroll reset + drawer close on route change (`:59-64`); modals conditionally mounted (`:656-659`).
- Broken: **"Vault: 92% Match" hardcoded** (`:593`) — shown even with empty vault because `hasVaultIssues` only checks certificates (`:55`); client admin email allowlist in bundle (`:66-71`); plan defaults to "Growth Pack" for everyone until/unless backend says otherwise (`:41-45` + store `:202`); "Daily pass resets at midnight IST" but store uses UTC date (`:566` vs store `:204`); credits as "Cr" (`:119,640`); "Tender Workspace" vs "Tenders Pipeline" naming confusion; sidebar lists every tender (no search, `maxHeight:180`).
- a11y: plan pill, credit pill, theme toggle, tender rows, org card are `div onClick` (`:597-642`, rail); JS hover color swaps (`:485-486`); logout icon-only with `title` only (`:464-489`).
- Fixes: real vault completeness from `profileCompletenessPct`; role-only admin; buttons/Links; "240 credits" pill; skeleton while store loads.

**`components/auth/ProtectedRoute.jsx` — 6/10** — fine guard with `state.from`; spinner doesn't spin (no keyframes loaded); `100vw` causes horizontal scrollbar; add role prop (`<ProtectedRoute role="admin">`).

### 2.3 Workspace

**`pages/Workspace.jsx` (857 LOC) — 3/10**
- Purpose: controller for `/workspace[/:tenderId]`; ~30 `useState`s; upload, chat, stage, compile, audit handlers; mounts 8 modals.
- Works: real parallel loads with unmount guard (`:174-231`); NOT_ELIGIBLE guard before stage spend (`:253-264`); real DOCX download (`:624-634`).
- Broken: first-run upload dead (`:314-318` vs `:689-705,845`); `refreshBackendTender` undefined (`:437`); double RAG charge (`:506`); 402 never detected -> canned answers with invented legal claims ("₹500 stamp paper", "LD 1%/week cap 10%") billed (`:538-568`); intake deductions mapped to wrong server stages (`:343-366`); "0 Credits Deducted" claim false (`:117`); `handleCopy` writes status strings to the clipboard (`:636,672-676`); "Downloaded" on compile failure (`:637-639`); BOQ export/final audit fail silently (`:647-666`); SSE unsubscribe ignored (`:369`); fake fallback tenders (`:445-480`); chat history lost on tender switch; stale effect deps (`:91-232`); bid capacity can display negative (`:684`).
- Perf: chat `inputPrompt` lives here (`:82`) -> every keystroke re-renders the whole workspace and re-parses all markdown.
- Fixes: hoist modals above early return; destructure; server-authoritative spend; `err.status`; error+retry instead of canned; store SSE cleanup in ref; move chat state into `WorkspaceChatStream`; `memo` rows; tabs in URL.

**`workspace/WorkspaceEmptyState.jsx` — 4/10** — dropzone + tender cards are `div onClick` (`:103-122,220-223`); no drag-over state; accept list includes `.zip` the other inputs don't (`:127`); "MAX 500 PAGES / 50MB" not checked client-side (`:155`); unsupported "Standardized for … NHAI, CPWD, MES, Railway" claim (`:322`); jargon badge (`:58`). Add plain subtitle "Upload the NIT PDF you downloaded from CPPP/GeM/state portal".

**`workspace/WorkspaceTopBar.jsx` — 5/10** — locked Stage 3 still clickable (`:190-192`); Tools menu lacks menu semantics/Esc/outside-click (`:217-326`); icon-only back (`:45-52`); no confirm before 25/60-credit spend (`:179`); title squeezed to 0 at 360 px (`:140`).

**`workspace/WorkspaceChatStream.jsx` (746 LOC) — 4/10** — Works: invalid-doc triage card, red-flag radar, real citation pills -> highlighted page. Broken: delete document without confirm (`:188-197`); transfer-to-vault no error handling (`:174-177`); false reassurance "Zero critical … detected" when extraction failed/pending (`:286,345-347`); "Gemini Grounded" on every message incl. canned (`:450`); quick chips not disabled while typing (`:632-668`) -> parallel paid calls; thumbs feedback never sent; single-line `<input>` unlabelled (`:711-716`); no `aria-live`; trace header/citation pills are div/span onClick (`:204,318`).

**`workspace/WorkspaceRightCanvas.jsx` — 5/10** — tabs conditionally mounted (good). Invented badge counts "5 Cl."/"5 Items" when 0 (`:83,88`); hardcoded subtitles (`:193-197`); no tab ARIA (`:95-133`); likely 0-height scroll panes on mobile (`flex:'1 1 0%', height:0` inside auto-height grid; `WorkspaceChatStream.jsx:62-64`, `:202`) — verify at 390 px.

**`workspace/TenderSummaryTab.jsx` — 5/10** — good structure (KPIs, dates, scope, docs, next step). Made-up defaults shown as fact: EMD 0 -> "NIL / Exempt · MSME GFR-170" (`:212-215`) even when extraction failed; PBG `??5`%, 120 d, 12 m DLP (`:238-241`); "Two-Cover System" (`:251`); key docs green-ticked (`:343`); "Refresh in a few seconds" with no auto-poll (`:76`). Show "Not found in NIT (p.–)".

**`workspace/EligibilityTelemetryTab.jsx` — 4/10** — turnover rule hardcoded 50% labelled "Statutory Requirement" (`:182`); A falls back to 3-yr avg (`:187`); local verdict overrides backend (`:217-238`); "EMD Exemption Verified" when `emdLakhs===0` (`:579-586`); 3/2/1 rule ignores count (`:613`); static all-green "Mandatory Statutory Checklist" (`:649-670`). Positive: "Do NOT spend credits" guard copy, JV solver link.

**`workspace/DocumentProofTab.jsx` (1018 LOC) — 4/10** — Works: real 150-DPI page with server highlight (`:250-255`), clause search, citation focus with pulse (`:162-185`). Broken: page count floored at 32 (`:155-159`); highlight box guessed from `ref.includes('4')` (`:272-283`); fake "GOVERNMENT OF INDIA / CPPP … BidBharo AI Verified Document OCR" page on image error (`:642-770`); "Verified Evidence" always shown (`:354`); "Ask Copilot" selector never matches real placeholder (`:208`); `isImgLoading` never set (`:40`); rules-of-hooks guard (`:31`).

**`workspace/BOQCorrigendaTab.jsx` — 5/10** — 0 items shows "No Items Matched Your Search" (`:379-384`); no corrigenda empty state; fake "Portal Live Monitored" (`:397`); NaN amounts when qty missing (`:304,338`); export button no-op without backendId (`:203`); read-only — no bidder rate entry / L1 helper; expand is div onClick (`:348`).

**`workspace/BidPackageCompilerTab.jsx` — 5/10** — not-eligible lock with labelled override checkbox (good, `:132-139`). DOCX compile not gated by `pipelineStage` and backend `generation.py` has no credit check -> free Stage 3 (`:315`); no cost shown; static 5-doc list, not per-tender; "0% commercial price leakage" overclaim (`:245`); re-download no error handling (`:373`).

**`workspace/GeminiThinkingBlock.jsx` — 2/10** — hardcoded 4 steps ignoring `thought.steps` (`:26-49`); cycles on 1.2 s loop (`:63-65`); 100 ms re-render timer (`:58-61`); "4 verified steps" fixed (`:168`). Theatre — replace with honest "Searching tender… / Writing answer…" + elapsed time + `aria-busy`.

**`workspace/CopilotMarkdown.jsx` — 6/10** — safe (no `dangerouslySetInnerHTML` anywhere in `src/`); citation buttons good. No italics/links, nested lists flatten (`:157`), tables as div grids (`:327-353`). Consider `react-markdown` + `remark-gfm` + citation plugin. `components/chat/CopilotMarkdown.jsx` is an unused re-export shim.

### 2.4 Workspace modals (none has `role="dialog"`, `aria-modal`, Esc, focus trap or focus restore)

- **`TenderIntakeScopeModal.jsx` — 6/10**: clear per-option cost + balance, Execute disabled when short (`:599-669`) — good. Dead `customTitle` (`:29`); category guessed from filename (`:38-50`); option cards div onClick instead of radiogroup (`:337-462`); no Top-up CTA beside disabled Execute; backdrop click loses selection (`:93`); Stage 1 copy omits per-question cost (`:373`).
- **`DocumentPreviewModal.jsx` — 4/10**: placeholder GSTIN/PAN/turnover/age/CA firm presented as real; unconditional "capacity higher than Estimated Tender Cost" (`:30-32,83,134,144`). Use `[[ACTION REQUIRED]]` tokens; block download while unresolved.
- **`CorrigendumDiffModal.jsx` — 1/10**: crashes (4 undefined identifiers, `:136-187`); reads `tender.corrigenda` (always `[]`) instead of `liveCorrigenda`; hardcoded fake diff 24->14 months, EMD ₹50->35 L (`:40-73,119`).
- **`TwoLayerAuditModal.jsx` — 6/10**: real API; clear blockers. Unused `onResolveFinding` (`:13`); "100% Submission Ready" overclaim (`:85`); silent failure in caller.
- **`EnvelopeLeakAuditModal.jsx` — 2/10**: scans chat text not Cover-1 docs (`Workspace.jsx:830`); empty chat => "COVER 1 VERIFIED"; fake 600 ms "Re-Scan" (`:57-63`); "Guarantees zero financial prices" (`:111`). Move server-side or remove.
- **`JVCalculatorModal.jsx` — 4/10**: wrong field `contract_period_years` (store uses `contractPeriodYears`) -> N always 1.5 (`:24`); pre-filled fake partner "Apex Road Builders LLP" and lead fallbacks make JV look qualified (`:23-44`); "Exceeds requirement" even when failing (`:104`); state reset on close.
- **`StandardFormsModal.jsx` — 2/10**: fabricated turnover FY21-24, work order "EE/PWD/DIV-IV/WO/2022-23/89", machinery, B=₹4.60 Cr under the user's company, copy-ready (`:76-158`). **Legal risk of false declaration.** Form A-G labels likely don't match CPWD PQ forms — verify. Fill from vault with gaps flagged, or remove.
- **`VaultQuickModal.jsx` — 4/10**: extraction failure still shows "Metrics Updated Successfully" (`:32-33`); `maxTurnoverACr = turnover*1.15` invented (`:44`); `similarWork` never saved; "Run Qualification Audit" runs nothing (`:241,309`); stale init from always-mounted state; labels unlinked.

### 2.5 Dashboard, Vault, Settings, Payments, Admin

**`pages/Dashboard.jsx` — 5/10** — Works: search (title/authority/ref), stage filter, two empty states (`:521,540`). Broken: no loading/error state -> "No Active Tenders" flashes every load; no sort/pagination; deadline plain text, closed tenders show "0d left" (store clamps `:147-149`); fake `⌘K` hint with no handler (`:313-331`); header/row grid misaligned (`:340` vs `:394`); "Load Sample Tender" passes non-File -> stuck "Processing" forever and burns daily pass (`:531-537`); "Verified & Eligible" under any score (`:170`); row stagger `idx*0.03` -> 3 s for 100 rows (`:370`); rows `motion.div` not focusable (`:366-381`); bid capacity formula inconsistent (`:94-96`). Fix: loading flag, deadline sort + urgency chips, real buttons, remove sample.

**`pages/CompanyVault.jsx` (1461 LOC) — 5/10** — Works: comprehensive field set and doc checklist (`:25-65`) with AI extraction. Broken: no GSTIN/PAN/Udyam regex or PAN⊂GSTIN cross-check; negatives allowed; one doc per type (`:184-187`) — contractors need many completion certificates; delete without confirm (`:1063,1165`); "Analyzed ✓" regardless of status (`:1027`); **sync effect overwrites unsaved edits after any upload** (`:139-170` + `:264`); Save only at top (`:480-488`), no dirty indicator / `beforeunload`; "/ 14 Analyzed" hardcoded vs 15 items (`:917`); fabricated yearly turnovers (`:217-224`); project client defaults "Government Authority", authority field never rendered (`:292`); PDF letterhead accepted but previewed with `<img>` (`:1277,1330,1383`); hardcoded years (`:120,220-222,294`). a11y: no `htmlFor`, icon-only remove buttons, tabs without semantics. Mobile: fixed `1fr 1fr`/4-col grids overflow (`:491,612,680,831,1105`); letterhead `minmax(400px,1fr)` (`:1187`).

**`pages/Settings.jsx` (963 LOC) — 4/10** — Works: server packs with fallback (`:59-81`); clear 15/+25/+60 stage diagram (`:383-441`); en-IN dates. Broken: free user shown "5 Tenders Growth Pack · Active Subscription · Verified" (`:109,121`); payment errors green with check icon, auto-hide 4 s (`:153,198-215`); three divergent plan feature lists (here `:100-119`, `razorpay.js:57-95`, `Admin.jsx:200-250`); stage costs hardcoded (`:396-439`); env var names shown to customers (`:458`); email prefs default opted-in (`:51-55`), failed toggle no rollback; "View Invoice" shows today's balance, never calls `GET /api/plans/invoice/{no}` (`:867-885`); placeholder values look like real data (`:635-653`); active tab white on `#3B82F6` ≈3.7:1.

**`services/razorpay.js` — 8/10** — Client sends only `plan_id` (`:162`); server resolves price, binds order, verifies HMAC with `compare_digest`, checks amount and tenant, idempotent (`plans.py:592-597,759`); webhook verified; demo path prod-gated. Gaps: `payment.failed` fires per retry while modal open (`:250-253,308-313`) -> can start second order; post-capture verify failure says "contact support" without payment/order IDs (`:293`); buyer GSTIN silently copied to notes (`:259`).

**`modals/CreditTopUpModal.jsx` — 6/10** — no "incl. 18% GST" (`:247-249`); 90-day expiry undisclosed; env var names in "unconfigured" notice (`:154`); every Buy button shows "Processing…" (`:287`); backdrop click closes mid-checkout (`:86`); state flag (not ref) for double-click; fallback prices may differ from server. Show loading until server packs load.

**`modals/PaymentSuccessModal.jsx` — 4/10** — fake defaults `INV-202611-000000`, balance 524 when `new_balance` undefined (`:20-25`); always CGST+SGST (`:300-305`) — needs IGST for inter-state; claims invoice emailed unconditionally (`:251-254`); `window.print()` prints whole page (`:33-35`); dark-only colours; unlabelled close.

**`pages/Admin.jsx` — 4/10** — component-level `isAdmin` check (`:443`) after hooks; `fetchMetrics` fires for everyone, 403 -> fake metrics rendered under "Live INR" (`:129-162,325-327`); fake fallback plans editable (`:199-251`); "refreshed from live database" toast before fetch resolves (`:541`); settings fetch failure silent, Save would overwrite real values with defaults (`:298-299`); per-keystroke refetch for tenants/logs (`:189,322,329-334`); tier change / suspend without confirm (`:337-355`); prefilled credit-grant reason defeats audit trail (`:60`). Fix: route-level `<RequireAdmin>`, remove fake fallbacks, debounce 300 ms, confirm destructive actions.

**`components/admin/*` — 5/10** — Overview: hardcoded "Llama 3.3 70B (Groq)" (`AdminOverviewTab.jsx:188`), no loading state, `minmax(400px)` overflow. Customers: good loading/empty and `overflowX:auto`; "Next" disabled by `length<20` guess (`:257`); `t.id.slice` throws if missing (`:124`). Plans: `effective_per_tender` free text drifts from price (`:315-321`); allows ₹0/0 credits; deactivate no confirm. Economics/Governance: **persisted but unused by backend** — label "not enforced" or wire up. Logs: "Timestamp (UTC)" over local time (`:73,98`); `overflow:hidden` clips on mobile (`:68`). Modals: `creditModalTenant.name` vs `company_name` -> "undefined" (`AdminModals.jsx:57`); "Invalid Date" (`:202`).

### 2.6 Common components
- `EmptyState` 7 — clear CTAs; unverifiable stamp "✓ Verified for CPWD, NHAI…" (`Dashboard.jsx:527`); icon lacks `aria-hidden`.
- `PageHeader` 7 — consistent; breadcrumb nav lacks `aria-label`/`aria-current` (`:33,45`).
- `GlassCard` 6 — `onClick` on div (`:162`); blur cost on low-end Android.
- `GlassBadge` 7 — fine.
- `BidKaroLogo` 6 — `<picture>` WebP+PNG, alt, `fetchPriority` (good); 960×228 assets displayed at ~160 px wide (6× oversize); no `width` attr -> CLS; ~200 lines unused SVG variants with colliding gradient IDs (`:93-300`); file/export name drift (`BidKaroLogo` vs `BidBharoLogo`).
- `Toast.jsx` — dead; 3+ pages hand-roll toasts. Adopt one.
## 3. Architecture

### 3.1 Bootstrapping & routing
- `src/main.jsx:3` and `src/App.jsx:23` both import `./index.css` (harmless dup; remove one).
- Provider order `ErrorBoundary > ThemeProvider > AuthProvider > BidKaroStoreProvider > BrowserRouter` (`src/App.jsx:76-80`). Store sits *outside* the router and wraps public pages too, so every public page mounts the store and its auth-sync effect.
- **Zero code splitting.** All 11 pages imported eagerly (`src/App.jsx:8-22`); no `React.lazy`/`Suspense` anywhere. Landing visitors download Admin, Workspace, Vault, Settings, Onboarding.
- Single `ErrorBoundary` at root (`src/App.jsx:25-72`): any render error in one tab blanks the entire app and shows raw `error.message` to users. No per-route boundaries, no error reporting (Sentry etc.).
- Catch-all `path="/*"` is wrapped in `ProtectedRoute` (`src/App.jsx:101-133`): any unknown public URL (`/pricing`, `/about`, typo) bounces anonymous users to `/login`. No public 404 page. Inner fallback `*` redirects to `/workspace` (`src/App.jsx:128`) — also no 404.
- `/faq` -> `<Navigate to="/#faqs">` (`src/App.jsx:90`): react-router does not scroll to hash; lands at top of landing.
- `/admin` only behind `ProtectedRoute` (auth), not role (`src/App.jsx:125`). Nav item visibility is computed client-side in `AppShell.jsx:66-77` from role **or a hardcoded email allowlist** including third-party addresses (`director@shivalikinfra.in`, `director@larsen-infra.in`) — shipped in the public bundle. Backend `require_admin_user` (`backend/app/core/security.py:143-157`) **also** grants admin to any email in `settings.admin_emails`, default hardcoded at `backend/app/core/config.py:129`. Password `/register` issues a token immediately with no email-ownership proof (`backend/app/api/auth.py:202`). **Critical: anyone who registers first with an unclaimed allowlisted address gets full admin API access.** Remove the email path entirely (role only, DB-seeded), empty the default, and require verified email.
- `ProtectedRoute` (`src/components/auth/ProtectedRoute.jsx`) has no role/onboarding awareness; loading screen copy "Authenticating BidBharo Workspace..." fine but uses `width: 100vw` (horizontal scrollbar on Windows).

### 3.2 Auth & session
- JWT stored in `localStorage` (`src/services/api.js:7-13,20-27`) key `bidkaro_access_token` + tenant id. Any XSS = full account takeover; no CSP in `vercel.json` or `nginx.conf` (nginx sets only X-Frame-Options/X-XSS-Protection/nosniff/Referrer-Policy, `nginx.conf:27-30`; `X-XSS-Protection` is obsolete). Recommend httpOnly SameSite=Lax refresh cookie + short-lived in-memory access token, plus a CSP (script-src self + accounts.google.com + checkout.razorpay.com).
- No refresh-token flow; 401 -> `clearAuth()` + `bidkaro:unauthorized` event (`api.js:91-96`). User silently dumped to `/login` mid-work; in-progress chat/forms lost.
- `AuthContext.fetchCurrentUser` clears auth on **any** error incl. network/5xx (`src/context/AuthContext.jsx:25-28`): a Render cold start or brief backend outage logs every user out. Only clear on 401/403.
- Auth context `value` object not memoized (`AuthContext.jsx:107`) — every consumer re-renders on any provider render.
- Login/register/verifyOtp each do token call + `getMe()` sequentially (`AuthContext.jsx:48-78`); fine, but error from `getMe` leaves token stored while UI thinks login failed.
- Cross-module signalling via `window` CustomEvents (`bidkaro:auth-changed`, `bidkaro:unauthorized`) instead of context — works but untyped, hard to trace.

### 3.3 State management — `src/context/BidKaroStoreContext.jsx` (890 LOC)
- One god-context holding credits, plan, daily pass, tenders, vault, invoices, ledger, plus 20+ mutators; value object rebuilt every render, not memoized (`:848-880`) -> every `useBidKaroStore()` consumer (AppShell, Workspace, all tabs, Settings, Vault, Dashboard) re-renders on any change (e.g. each credit tick).
- **Exposes raw setters** `setCredits`, `setPlanTier`, `setCompanyVault` and `resetCleanState` (sets credits to 100 client-side, `:836-845`). `Workspace.jsx` imports these (`:508` sets credits from RAG response).
- **Client-authoritative billing logic.** `runTenderStage` (`:590-703`) checks `credits < requestedDelta` locally, deducts locally, advances `pipelineStage` locally, then fire-and-forgets `api.consumeCredits` (`:656-670`). On backend rejection the catch only calls `refreshCredits()`; the tender stays unlocked at the higher stage until reload. Server must be source of truth: call API first, advance stage on success.
- `STAGE_COSTS = {1:15, 2:40, 3:100}` hardcoded client-side (`:4`) — drifts from admin-configurable plans (AdminPlansTab).
- Daily free pass tracked in `localStorage` (`:206-255`); clearing storage "restores" it in UI. Date uses UTC `toISOString().slice(0,10)` (`:204`) while UI copy says "Resets at midnight IST" (`AppShell.jsx:566`) — off by 5.5 h.
- Side effects inside state updater: `deductCredits` calls `setLedgerHistory` inside `setCredits(prev => ...)` (`:721-734`) — StrictMode double-invokes updaters -> duplicate ledger rows in dev; anti-pattern.
- Ledger balance computed from stale closure `credits - requestedDelta` (`:633,692`).
- **Filename-based "document classification"** in `createUploadedTender` (`:425-456`): `fnameLower.includes('pan')` flags any file containing "pan" — `Gram_Panchayat_NIT.pdf`, `Zila Panchayat`, `company`, `expansion`, `Japan` — as a **PAN card** and refuses NIT analysis. `includes('gst')` likewise. Panchayat tenders are a core MSME market. Delete; let the backend classifier decide.
- **Hardcoded developer PII**: `identifiedSubject: isAadhaar ? '<developer real name>' : ...` (`:477,490`) — every user's Aadhaar-named upload will be labelled with this personal name. Remove immediately.
- Upload is fire-and-forget (`:521-534`): no progress, no error surfaced (only `console.warn`), optimistic tender with `backendId:null` remains "Processing" forever on failure; no retry. No size/type validation here.
- Startup sync is a sequential waterfall vault -> credits -> tenders (`:351-376`) with no `loading`/`error` flags exposed; pages cannot distinguish "loading" from "empty" (first paint shows "No active tenders" and `0 Cr`, plan "Growth Pack" default `:202` — a free user briefly/permanently sees a plan they never bought).
- Credits shown as **"Cr"** everywhere (131 occurrences, e.g. `AppShell.jsx:119,640`, store ledger `:313,632`). In India "Cr" universally means **crore (₹1,00,00,000)**; the same UI also shows tender values in Cr (`estimatedValueCr`). "-40 Cr" next to a ₹25 Cr tender is genuinely misleading. Rename to "credits"/"cr." -> use a coin icon + "credits".

### 3.4 Data fetching — `src/services/api.js` (895 LOC, 99 methods)
- Class singleton with a generic `request()` (`:68-114`). Reasonable base, but:
  - No timeout/`AbortController`; requests can't be cancelled on unmount or tab switch -> setState-after-unmount races and stale tender data when switching tenders fast.
  - No retry/backoff (Render free tier cold starts 30-60 s => first request after idle fails).
  - Error parsing: `errData.detail || ...` (`:100`) — FastAPI 422 returns `detail` as an **array**, producing `"[object Object]"` toasts. `err.status` not attached in `request()` (only in `_parseAuthError`), so callers can't branch on 402/403/409.
  - Unused `isRetry` param (`:68`); duplicate aliases (`getTenderDetail`=`getTender`, `connectTenderStatusSSE`=`subscribeTenderStatus`, `clearToken`=`clearAuth`).
  - 14 other raw `fetch` calls in api.js bypass `request()` (download helpers, auth) — inconsistent headers/error handling.
  - `getBOQExportUrl` (`:578`) returns relative path ignoring `VITE_API_URL`, unlike `getTenderPageImageUrl` (`:494`). Breaks on split-origin deploys.
- **SSE without auth**: `new EventSource(url)` (`:507`) can't send `Authorization`; backend `/{tender_id}/status` uses `get_optional_user` and does not check tenant (`backend/app/api/tenders.py:500-522`). Any party holding a tender UUID can stream its progress. `onerror` closes permanently (`:538-541`) — no reconnect, so one proxy hiccup kills progress UI. Use `fetch` + ReadableStream with bearer header or a short-lived signed stream token; add reconnect with `Last-Event-ID`.
- **Page images via `<img src>` without auth** (`api.js:494-502`; backend `tenders.py:410-417` `get_optional_user`, query filters only by `tender_id`, no tenant check) -> cross-tenant document page exposure by UUID. Also `scalar_one_or_none()` on a multi-doc tender raises `MultipleResultsFound` (500). Serve via signed URLs or blob fetch with bearer.
- **God file verdict**: yes — auth, newsletter, vault, letterhead, tenders, SSE, RAG, compliance, BOQ, corrigenda, compile, downloads, credits, Razorpay, discovery, onboarding, trial, admin all in one class. Split into `api/http.js` + domain modules (`auth`, `vault`, `tenders`, `billing`, `admin`), generate types from FastAPI OpenAPI (`openapi-typescript`), and wrap reads in **TanStack Query** (cache, dedupe, retries, background refetch, `isLoading/isError`, optimistic mutations with rollback — exactly what the store hand-rolls badly).
- No SWR/React Query; every page re-fetches on mount; no cache invalidation (e.g. vault edits don't refresh eligibility unless page manually calls `refreshCompanyVault`).

### 3.5 Styling system
- No Tailwind. Single global `src/index.css` (1418 LOC, 191 CSS vars, `[data-theme="light"]` overrides x13) + **2,409 inline `style={{}}` objects vs 351 `className`s** in live code, **634 hardcoded hex colours in JSX**. Tokens exist but are bypassed (e.g. `#10B981`, `#94a3b8` in `AppShell.jsx:453,474,540`), so light theme breaks wherever hex is used.
- Hover via `onMouseEnter/onMouseLeave` mutating `e.currentTarget.style` (`AppShell.jsx:485-486`) instead of CSS `:hover` — no keyboard-focus equivalent.
- **Spinners never spin**: `.spin`/`@keyframes spin` exist only in unimported `styles/global.css:1258-1261`; `index.css` has neither and no `animate-spin`. 17 live usages (`ProtectedRoute.jsx:38`, `GuestTrial.jsx:475,522`, `LandingPage.jsx:1783`, inline `animation:'spin'` `Auth.jsx:852`, …) render static icons -> users think the app froze.
- **Dead CSS**: `src/styles/global.css` (1261), `src/styles/marketing.css` (229), `src/styles/tokens.css` (156), `src/App.css` are imported by nothing. Two competing token sets (tokens.css vs index.css vars). Delete or consolidate.
- Only **4 `@media` rules in the whole app** (`index.css:1083,1137`; dead global.css has 2 more). Responsiveness relies on 2 utility classes (`hide-mobile`, `show-mobile-only`). Inline-styled grids/fixed widths can't respond. On <=768px the top bar hides daily pass + vault pill but keeps plan + credit pills; 3-pane workspace collapses to stacked via `.workspace-split-grid` only.
- Fonts: 4 families render-blocking from Google (`index.html:18-19`) + **"Google Sans" hot-linked from a versioned private gstatic path** (`index.css:2-30`). Google Sans is Google-proprietary, not licensed for third-party sites, and the v76 URL will break when rotated. `ThemeContext` sets `data-font` (default `'geist'`, `ThemeContext.jsx:16`) but Geist is never loaded. Self-host 1 variable sans (Inter/Geist/Plus Jakarta) + 1 mono, add Devanagari subset (Noto Sans Devanagari) for Hindi.
- Glassmorphism: 23 `backdrop-filter` rules + 37 inline `backdropFilter` — expensive on low-end Android (the MSME majority). No `prefers-reduced-motion` anywhere.

### 3.6 Theme
- `ThemeContext` applies `data-theme` in a `useEffect` (`ThemeContext.jsx:34-69`); `index.html` has no inline pre-paint script -> flash of dark theme for light-mode users on every load. Add a 5-line inline script in `<head>` reading `bidkaro_theme`.
- Default theme `'dark'` (`:8`), ignoring OS preference; `'auto'` supported but not default. Theme toggle in rail is a `<div onClick>` (`AppShell.jsx` rail footer) labelled "Obsidian Dark"/"Alabaster Light" — cute but unclear.

### 3.7 Accessibility (app-wide)
- 12 `aria-*` attributes and 3 `role=` in ~24k live LOC. 84 `<label>` vs **4 `htmlFor`** -> most inputs unlabelled for screen readers.
- Clickable `<div>`s: plan pill, credit pill, theme toggle, sidebar tender rows, org card (`AppShell.jsx:597-642` etc.) — not focusable, no Enter/Space.
- 26 inline `outline: 'none'` + `outline:none` in CSS, **zero `:focus-visible` styles** -> keyboard users can't see focus.
- Modals: no focus trap / `aria-modal` / Esc handling found app-wide (see per-component sections).
- No skip link, no `<h1>` discipline, document `<title>` never changes per route.

### 3.8 i18n
- None. No i18n library, no Hindi strings, no `lang` switching, no Devanagari font. All money formatting ad hoc (some `toLocaleString('en-IN')`, many template strings). For Indian MSMEs (many Tier-2/3 contractors), Hindi (and later Marathi/Tamil/Telugu/Gujarati) + plain-language glossary is a differentiator. Use `react-i18next` or `lingui`, ICU messages, `Intl.NumberFormat('en-IN', {style:'currency', currency:'INR'})` + lakh/crore helper.

### 3.9 SEO (public pages)
- Pure CSR SPA: `index.html` has one static `<title>`/description (`index.html:10-11`); no per-route titles, no OpenGraph/Twitter tags, no canonical, no JSON-LD (Organization, SoftwareApplication, FAQPage), no `robots.txt`, no `sitemap.xml`, no web manifest in `public/`. `/blog` content invisible to crawlers that don't execute JS well; social shares show no preview.
- Fix: prerender public routes (`vite-plugin-ssr`/Vike, `vite-react-ssg`, or move marketing to Astro/Next) and add react-helmet-async (or React 19 native `<title>` in components) per page.

### 3.10 Performance & bundle
- `npm run build` OK (vite 8.3.0, 365 ms): **one JS chunk `dist/assets/index-P6A26j6a.js` 1,003.95 kB (267.59 kB gzip)** + CSS 30.77 kB (6.97 kB gzip). Vite warns >500 kB. Build wrote to `dist/` (git-ignored; not committed).
- Causes: no route splitting; 2.4k inline style objects bloating JSX; framer-motion pulled in by Landing/Dashboard/Settings/GuestTrial; everything eager.
- `recharts` dependency imported only by dead `pages/archive/CompanySubPages.jsx` -> remove from `package.json`.
- `public/` ships ~1.2 MB of unreferenced assets: `BidBharo-logo.png` 663 kB, `bidkaro-lightning-logo.png` 302 kB, `bidkaro-lightning-logo.svg`, `favicon.svg`, `icons.svg`. Logo variants are 60 kB WebP / 150 kB PNG — a logo should be a <10 kB SVG.
- Google Identity script loaded on **every** page including landing (`index.html:21`) — load only on `/login`/`/signup`.
- `GeminiGlowBackground.jsx` (242 LOC canvas/aurora) is **not imported anywhere** — dead, so no runtime cost today; delete.
- Render-blocking font CSS from 2 Google endpoints + 4 families.

### 3.11 Dead code
- `src/pages/archive/` — 23 files, **6,034 LOC**, imported by nothing. They import `'../data/mockData'` which resolves to non-existent `src/pages/data/` -> they wouldn't even compile if re-enabled. Lint noise (Landing.jsx 29 warnings). Delete (git history keeps them).
- `src/pages/TenderDiscovery.jsx` (805 LOC) — unrouted since commit `e24c70e`; no importers.
- `src/data/mockData.js` (87) — only archive uses it.
- `src/components/layout/TenderWorkspaceHeader.jsx`, `src/components/common/GeminiGlowBackground.jsx`, `src/components/Toast.jsx` (each page reimplements its own `showToast`, e.g. `CompanyVault.jsx:172`), `src/components/chat/CopilotMarkdown.jsx` (re-export shim, unused), `src/assets/{hero.png,react.svg,vite.svg}`, `src/App.css`, `src/styles/*.css`.
- Total removable: ~9,800 LOC + ~1.2 MB public assets.

### 3.12 God components (live code, LOC)
LandingPage 1818 · CompanyVault 1461 · Auth 1454 · DocumentProofTab 1018 · OnboardingWizard 1006 · Settings 963 · BidKaroStoreContext 890 · api.js 895 · Workspace 857 · WorkspaceChatStream 746 · Admin 732 · GuestTrial 677 · TenderIntakeScopeModal 677 · EligibilityTelemetryTab 678 · AppShell 664. Most of the bulk is inline style objects; extracting a 15-component UI kit (Button, Pill, Card, Tabs, Modal, Field, Table, Badge, EmptyState, Skeleton) would cut 30-40%.
- Prop drilling: Workspace passes 5-10 props (`currentTender`, `liveCompliance`, `setInputPrompt`, `setFocusedClause`, modal setters) into each tab; a `TenderWorkspaceContext` or URL state (`/workspace/:id/:tab?clause=`) is cleaner and makes tabs deep-linkable.

## 4. Lint (`npx oxlint`, config `.oxlintrc.json` = react+oxc plugins)
- Exit 1. **31 errors, ~322 warnings**.
- Errors — all `react-hooks(rules-of-hooks)`: early `return null` before hooks in `DocumentProofTab.jsx:31` (11 hooks), `BOQCorrigendaTab.jsx:24` (3), `BidPackageCompilerTab.jsx:34-35` (2), `JVCalculatorModal.jsx:18` (11), `EnvelopeLeakAuditModal.jsx:17-18` (2), `StandardFormsModal.jsx:19-20` (2). Fix: move guard below hooks or split into `X` (guard) + `XInner` (hooks). **Liveness checked**: none crash today (0->N hooks uses mount dispatcher; tabs are conditionally mounted; the 3 modals are always-mounted with `isOpen`, so their state resets on every close — JV inputs lost). Adding any hook above a guard (e.g. Esc `useEffect`) *will* crash.
- **Config gap: `no-undef` not enabled.** It would have caught the live crash in `CorrigendumDiffModal.jsx:136-187` (4 undefined identifiers) and `Workspace.jsx:437` (`refreshBackendTender` not destructured, `:28-43`). Enable `eslint/no-undef` immediately.
- Warnings: 288 `no-unused-vars` (mostly unused lucide imports — also bloats parse time), 12 `set-state-in-effect` (e.g. `Auth.jsx:119`, `CompanyVault.jsx:141`), 10 `only-export-components` (breaks Fast Refresh), 5 `exhaustive-deps` (`Auth.jsx:150`, `Workspace.jsx:110`, `GeminiThinkingBlock.jsx:64`, `TenderDiscovery.jsx:101`), `no-dupe-keys` `LandingPage.jsx:670` (duplicate `padding`), `purity` `GeminiThinkingBlock.jsx:82` (`Math.random` in render), 3 `no-unused-expressions` (archive).
- Worst files: archive/Landing 29, DocumentProofTab 23, LandingPage 19, Auth 18, JVCalculatorModal 16, Admin 15, api.js 13.
- Add `react-hooks` + `jsx-a11y` plugins to `.oxlintrc.json`, make CI fail on errors, add `ignorePatterns: ["src/pages/archive/**"]` until deleted.
## 5. "10/10 target" redesign proposal

### 5.1 Principles
1. **Server is truth.** Credits, stages, verdicts, readiness come from API; UI shows pending/optimistic states with rollback.
2. **Plain language first, jargon second.** Every procurement term (EMD, PBG, PQ, BOQ, NIT, corrigendum, L1, MSE exemption, two-envelope, DSC, GeM/CPPP) gets a hover/tap glossary chip with a one-line Hindi + English explanation.
3. **Deadline-driven.** A bidder's world is "what closes next and am I eligible". Every list sorts by closing date with urgency colours; every tender shows days-left + bid-submission checklist progress.
4. **Mobile-capable, desktop-optimised.** Contractors read on phone (WhatsApp-forwarded NITs), compile on desktop. Phone: inbox, verdict, checklist, chat. Desktop: full workspace.
5. **Trust over theatre.** Remove fake metrics ("92% Match", hardcoded stats), "Gemini thinking" theatrics, and glass glow. Show sources (page + clause) for every AI claim.

### 5.2 Information architecture
```
Public:  /  /pricing  /solutions  /how-it-works  /blog/:slug  /glossary/:term (SEO)  /contact  /legal/*  /try
App:
  Home (Today)            – deadlines this week, blockers, credits, vault gaps
  Tenders
    Inbox/Discovery       – matched tenders feed (CPPP/GeM/state portals) + "Upload NIT"
    Pipeline (kanban)     – Shortlisted -> Analysing -> Eligible? -> Preparing -> Submitted -> Result (L1/Won/Lost)
    /tenders/:id          – workspace (tabs in URL)
  Company Vault           – Profile · Financials · Experience · Certificates · Documents · Letterhead
  Documents               – generated packages, versions, downloads
  Billing                 – plan, credits, invoices (GST), usage
  Settings                – team/members, notifications (email/WhatsApp), language, theme
  Admin (role-gated, separate lazy bundle /admin/*)
```
- Nav: left rail with 5 items (Home, Tenders, Vault, Documents, Billing) + Cmd/Ctrl-K command palette (Linear-style) for "open tender", "upload NIT", "ask copilot", "add project".
- Credits: single neutral pill "240 credits" in top bar; cost preview on every paid button ("Run eligibility · 25 credits").

### 5.3 Key screens
**Tender Inbox / Discovery feed** (re-enable `TenderDiscovery` properly)
- Row: title, authority, location, value (₹ lakh/crore formatted), EMD, closing date + days-left badge, match score with "why" tooltip (category, turnover, location, past work), actions: Save, Analyse (cost), Dismiss.
- Filters as chips: state, department, value band, category (Civil/Electrical/Supply/Services), MSE-exempt EMD, closing within N days. Saved searches + daily email/WhatsApp digest.
- Empty state teaches: "Complete vault to get matched tenders".

**Bid pipeline kanban** (replace Dashboard grid)
- Columns per stage; cards show deadline, readiness %, blockers count, owner avatar. Drag to move; WIP counts; list view toggle; calendar view of closing dates and pre-bid meeting dates.
- Bulk actions; archive after result; outcome capture (L1 rank, quoted vs L1 value) -> learning loop.

**Workspace** (`/tenders/:id/:tab`)
- Header: title, authority, ref no., closing countdown, EMD/PBG/tender fee, stage stepper (Read -> Check eligibility -> Gather proofs -> Compile -> Submit), primary next-action button.
- Left: outline/tabs (Summary, Eligibility, Documents & proofs, BOQ, Corrigenda, Package, Q&A). Centre: content. Right (collapsible): source PDF viewer synced to clicked clause + Copilot chat with citations that jump the PDF.
- Eligibility as a checklist table: criterion · required · your value (from vault) · status (Pass/Fail/Needs doc) · fix action ("Upload completion certificate", "Consider JV").
- Package tab: ordered envelope builder (Technical / Financial), each item with source (vault doc / generated form / upload), sign-and-stamp flags, final pre-submission audit, export ZIP + DOCX/PDF.
- Mobile: tabs become bottom sheet; PDF pane hidden behind "View source".

**Today / Home**: "3 bids close this week", "2 blockers", "Vault: 4 docs expiring", "Credits: 240 (~6 analyses)".

**Onboarding**: 3 steps max (company name + GSTIN auto-fetch -> category/states -> first tender upload or pick from feed). Defer vault depth to contextual prompts when a tender needs it.

### 5.4 Design system
- Adopt Tailwind v4 (CSS-first tokens) or CSS Modules + a token file; generate tokens (color, space 4-pt, radius, shadow, type scale) once; ban hex in JSX via lint rule.
- Component kit on Radix UI / React Aria primitives (Dialog, Tabs, Popover, Tooltip, Select, Toast) for free focus-trap, Esc, ARIA, keyboard. shadcn/ui is a fast path.
- Typography: one sans (Inter/Geist) + Noto Sans Devanagari + one mono; self-host, `font-display: swap`, subset.
- Colour: keep Cobalt primary + Orange accent; semantic status set (pass/warn/fail/info) with AA contrast in both themes; drop glass/backdrop blur on data surfaces.
- Motion: 150-200 ms ease-out, respect `prefers-reduced-motion`; remove ambient particle/glow effects.
- Data formatting helpers: `formatINR`, `formatLakhCrore`, `formatDeadline` (IST), relative time.
- Skeletons for every async list; standard EmptyState and ErrorState with retry.

### 5.5 Engineering foundation
- TanStack Query + domain API modules + OpenAPI-generated types (or migrate to TypeScript incrementally).
- Route-level `lazy()` + per-route error boundaries; admin as separate chunk; target <150 kB gzip initial for landing.
- Public site prerendered (Vike/vite-react-ssg or Astro) with per-page meta, OG images, sitemap, FAQ/Organization JSON-LD, Hindi landing `/hi`.
- Auth: httpOnly refresh cookie + memory access token; CSP; SSE via authenticated fetch-stream.
- i18n: react-i18next, `en` + `hi` first.
- Observability: Sentry + product analytics funnel (landing -> try -> signup -> first analysis -> first package).
- CI: oxlint (react-hooks, jsx-a11y) blocking, Playwright smoke for the funnel, Lighthouse CI budget.

### 5.6 What leaders do that BidBharo lacks
- **Linear**: Cmd-K palette, keyboard-first, instant optimistic UI with sync engine, crisp minimal visual language, URL-addressable everything.
- **Notion**: unified blocks/documents, templates gallery (here: bid response templates, standard forms library), comments & mentions on any block, team permissions.
- **Loopio / Responsive (RFPIO)**: content library of approved answers with owners & review cycles; project kanban with assignees, due dates, reminders; collaboration (SMEs assigned to sections); analytics on win rate.
- **AutogenAI**: source-grounded drafting with inline citations, tone/compliance checks, "win themes", side-by-side requirement->response traceability matrix.
- **Indian-market specifics** (GovTender aggregators like TenderTiger/BidAssist): alert digests by email/WhatsApp, portal coverage (CPPP, GeM, state eProc), corrigendum alerts, past award/L1 price intelligence.
- Missing here: team collaboration (multi-user, assignments, comments), notifications/reminders, version history of generated packages, approval workflow before submission, analytics (win rate, pipeline value), content library, WhatsApp channel, Hindi.
