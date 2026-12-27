# BidBharo UX Spec v2: user psychology, page contents, controls, copy and design system

Status: build blueprint for branch `ui-ux-rework`. Every page in the app is built from this document. If the code and this spec disagree, fix one of them; don't let them drift apart.

---

## 1. Who we design for

**Primary user: the owner or bid clerk of a works contractor.** That means civil, electrical, water, roads or maintenance firms with 5–80 people, based in a tier-2 or tier-3 city. The firm bids on state NIC portals, CPPP, IREPS and GeM, and is usually registered as an MSE. The user is 30–60 years old, reads NITs forwarded on WhatsApp on a phone, and builds bid files on a desktop. They are fluent in procurement practice and impatient with software jargon. Their papers live in physical files and scanned PDFs.

**The job they hire us for:** "Tell me fast whether I can bid on this tender, what will get me rejected, what I must submit, and by when. Then help me make the file."

**What is going on in their head, and what each design rule responds to:**

| Force | What it means | Design response |
|---|---|---|
| Fear of technical rejection | One missing certificate or one wrong turnover figure means months of work are lost | Lead with the rejection risks. Every verdict lists the *reason* and the *fix* |
| Deadline pressure | Bid submission closes at a fixed date and hour, with no extension | The closing countdown is visible everywhere a tender appears. Orange is reserved for time |
| Money sensitivity | Tender fee, EMD and our credits are all costs | The price sits on every paid button *before* the click. Failed work is refunded automatically, and we say so |
| Distrust of AI claims | "AI says eligible" is worthless without the clause | Every claim links to its page and clause. Unverified items are labelled unverified, never shown green |
| Low patience for setup | They will not fill a 6-step wizard before seeing value | Value first: the first tender works with zero setup. Ask for company data only when a check needs it |
| Familiar mental model | Files, checklists, stamps, envelopes (Cover 1 / Cover 2) | Use their nouns: *tender*, *bid file*, *checklist*, *proof*, *stamp*. Never *pipeline orchestration* or *telemetry* |
| Shared, messy devices | Office PCs are shared | No sensitive data left in localStorage. Sign-out clears everything |

**Principles, in priority order**
1. **Server is truth.** Credits, stages, verdicts and readiness come from the API. The UI never invents a number.
2. **One primary action per screen.** It is the filled navy button. Everything else is secondary or tertiary.
3. **Show the reason, then the fix.** A ✗ without a next step is a dead end.
4. **Proof over persuasion.** Page and clause links beat badges.
5. **Plain words.** Procurement terms stay, because users know them, but each gets a glossary tooltip. Software terms go.
6. **Calm by default, loud only for deadlines and rejection risks.**

---

## 2. Information architecture

```
Public                        App (signed in)
/            Landing          /today              Today (home)
/pricing     Pricing          /find               Find tenders (live feed)
/try         Try one tender   /tenders            My tenders (board + list)
/login       Sign in          /tenders/:id/:tab   Tender (overview · eligibility · documents · boq · changes · bid-file · ask)
/signup      Create account   /company/:section   Company (details · finances · works · documents · letterhead)
/contact /privacy /terms /refunds                 /billing   Credits & invoices
*            404              /settings           Settings
                              /admin/*            Admin (role-gated, lazy chunk)
```

Legacy paths redirect: `/workspace` → `/tenders`, `/workspace/:id` → `/tenders/:id/overview`, `/dashboard` → `/tenders`, `/discovery` → `/find`, `/vault` → `/company`, `/plans` → `/billing`, `/app` → `/today`.

**App shell**
- Desktop (≥ 1024 px): a 232 px left rail with the logo, then **Today · Find tenders · My tenders · Company · Billing**. Settings and Admin sit at the bottom of the rail, with the user menu.
- Top bar: page title, a global "Add tender" button, the credits pill ("240 credits"), and the account menu.
- Mobile (< 768 px): the left rail collapses. A bottom tab bar shows Today · Find · Tenders · Company. Billing and Settings move to the account menu.
- The browser tab title changes per page: `"<Page> · BidBharo"`.
- Skip link, visible focus rings, and Esc closes any overlay.

---

## 3. Page specs

Notation: **Job** = the one thing the page must achieve. **Primary** = the single filled button.

### 3.1 Landing `/`
- **Job:** convince a contractor in 10 seconds that this reads tenders and checks eligibility with proof, then get them to try it free.
- **Hero** (left-aligned text, product proof on the right):
  - H1: "Know if you can bid before you spend a rupee on the tender."
  - Sub: "Upload the NIT or pick an open tender. BidBharo checks every eligibility clause against your company papers, shows the page each rule came from, and prepares the forms you submit."
  - **Primary:** "Check a tender free" → `/try`. **Secondary:** "Sign in".
  - Right side: a static, real-looking *eligibility sheet* — a sample tender, 5 checklist rows with pass/fail/needs-document and page numbers, and a verdict stamp. It shows the product, not a mood.
- **How it works** (a genuine sequence, so numbered): 1 Add a tender (upload the NIT or pick from the live feed) → 2 See what qualifies and what gets you rejected, with page proof → 3 Download the bid file: forms, cover letter, document checklist.
- **What it checks:** turnover, similar work (1×80 / 2×50 / 3×40), bid capacity, EMD and MSE exemption, required documents, corrigenda. One line each, in plain language.
- **Where tenders come from:** CPPP, GeM, IREPS, state portals (text, no fake logos).
- **Pricing teaser:** "Pay per tender. 15 credits to read a tender, 25 to check eligibility, 60 for the bid file. First read every day is free." Link to `/pricing`.
- **Your documents:** stored encrypted, visible only to your company, delete any time. Link to Privacy.
- **FAQ:** 6 questions, plain answers, no marketing language.
- **Footer:** product links, legal (Privacy, Terms, Refunds), contact email.
- **Remove:** invented stats, testimonials, "Watch 2-min walkthrough" (no video exists), glow and particle effects.

### 3.2 Pricing `/pricing`
- **Job:** show exactly what things cost, before signup.
- Content: what a credit buys (table: Read a tender 15 · Check eligibility 25 · Make bid file 60 · Ask a question 1). Credit packs come from `GET /api/plans` (price incl. GST shown separately, credits, validity). Free daily read. Refund rule: "If we can't read your document, the credits come back automatically."
- **Primary:** "Create free account".

### 3.3 Try `/try` (no account)
- **Job:** a first "aha" with zero friction.
- Controls: a drop zone that is a real `<button>` with a keyboard file picker. Accepts PDF up to 25 MB, and the limit is shown. A progress step list with real states.
- Result: tender name, authority, closing date, value, EMD, and the top requirements with page numbers. Rows are shown neutral, *not* green, because we don't know the company yet.
- **Primary after the result:** "Create free account to check if you qualify". The trial tender carries over.
- Errors explain the cause and the next step ("This PDF has no readable text. It's probably a scan. Try the text PDF from the portal.").

### 3.4 Sign in / Create account `/login` `/signup`
- One column, max 400 px wide. "Continue with Google" comes first. Then email: Send code → 6-digit code input (`inputMode="numeric"`, `autoComplete="one-time-code"`) → done. Password sign-in sits behind "Use password instead".
- Signup asks for company name only. Marketing consent is **unticked** by default. Links to Terms and Privacy.
- The resend timer shows 30 s, not the expiry time.

### 3.5 Today `/today` (default after sign-in)
- **Job:** "What needs me now?"
- Sections, in this order:
  1. **Setup checklist** (only until done): Add company details · Add your last 3 years' turnover · Add a completed work · Add your first tender. Each item has a direct link, and progress shows as "2 of 4 done". It replaces the blocking onboarding wizard.
  2. **Closing soon:** tenders in My tenders with stage `new|reviewing|preparing`, sorted by closing time. Each row: countdown (orange if ≤ 3 days, red if closed), title, authority, verdict stamp (small), next step button ("Check eligibility", "Make bid file", "Open").
  3. **Needs attention:** tenders that failed processing (reason + "Upload again"), eligibility blockers (reason + fix link), and company documents expiring within 30 days.
  4. **New matches:** the top 5 from Find tenders, using the user's state and category; "See all" → `/find`.
- Header right: the credits pill with an estimate ("≈ 6 tenders").
- Empty state (no tenders): "Add your first tender: upload the NIT PDF or pick one from open tenders." Two buttons.

### 3.6 Find tenders `/find`
- **Job:** discover tenders worth bidding on.
- Controls: a search input (work, department, place, tender ID); filters for state, type (works/goods/services/consultancy), closing window, sort, MSE preference, "Only likely eligible"; "Load more".
- Result row: portal + portal ID, title, buyer, closing countdown, place, value, EMD, a verdict chip with an expandable "Why", "Source listing" link. **Primary per row:** "Analyse · 15 credits" → imports and opens the tender.
- States: vault incomplete → banner "Add turnover and completed works to see which tenders you qualify for"; feed not configured → "Live tenders are not switched on yet."; empty → reset filters.

### 3.7 My tenders `/tenders`
- **Job:** manage every bid from first look to result.
- View toggle: **Board** (default on desktop) | **List** (default on mobile).
- Board columns map to `bid_stage`: **New · Reviewing · Preparing · Submitted · Result** (won / lost / dropped grouped, with a filter). The column header shows the count.
- Card: title (2 lines), authority, closing countdown, value, a small verdict stamp, and a processing state if analysis is running. Card menu: Move to… (stage), Open, Delete (with confirm).
- List columns: Tender · Closes · Value · EMD · Eligibility · Stage · Next step. Sortable by closing.
- Toolbar: search, a "Closing within" filter, and **Primary: "Add tender"** (opens the Add tender dialog).
- **Add tender dialog**, two tabs:
  - **Upload files:** NIT plus optional BOQ / corrigenda. PDF, DOCX, XLSX, XLS, max 50 MB each. Cost line: "Reading this tender uses 15 credits (free once a day). You'll get them back if we can't read it."
  - **Pick an open tender** → links to Find.

### 3.8 Tender `/tenders/:id/:tab`
**Header** (sticky):
- Back link "My tenders"; title; authority · ref no · portal.
- Facts row: Closes (countdown + IST date and time) · Value · EMD (+ exemption note) · Tender fee.
- A stage selector (dropdown of the `bid_stage` values).
- **Primary next action**, which depends on state:

| State | Primary |
|---|---|
| processing | none (progress shown) |
| error | "Upload again" |
| read, eligibility not paid | "Check eligibility · 25 credits" |
| eligibility done | "Make bid file · 60 credits" |
| bid file exists | "Download bid file" |

- A verdict stamp (the signature element): **Eligible** (green), **Not eligible** (red), **Check needed** (amber), **Add company details** (grey).

**Tabs**, each held in the URL:
1. **Overview:** what the work is (scope, 3–5 lines), key dates (published, pre-bid meeting, closing, opening), money (value, EMD, tender fee, performance security %), contract period, evaluation (single/two cover), documents to submit (count → Documents tab), risks found (red flags, each with page). Unknown values show "Not found", never invented defaults and never "not in the document"; a list under the facts says what was not found and what to do about it. An "Ask or search this tender" box stands on top.
2. **Eligibility:** paywall state if unpaid (what you'll get, price, button). Paid → a checklist table: Requirement · Required · You have · Result · Proof. Result is one of ✓ Meets / ✗ Falls short / ? Missing info / — Not checked. Each row expands to the exact clause text, a page link that opens the PDF viewer, the rationale, and the **fix** ("Add completion certificate for a work ≥ ₹1.6 Cr", "Consider a JV", "Ask a pre-bid question"). The top summary gives the counts and the blocking reasons.
3. **Documents:** what you must submit. A list from `key_documents_required` plus mandatory requirements in the document category, each matched to a Company document (Ready / Expired / Missing → "Upload to Company"). The list can be printed.
4. **BOQ:** item table (no, description, qty, unit, rate, amount) with totals, plus "Download BOQ (Excel)". Empty → "No BOQ found. Upload the BOQ file (.xls/.xlsx)." with an upload button.
5. **Changes:** corrigenda list (date, what changed, old → new, page). Upload a corrigendum.
6. **Bid file:** paywall if unpaid. Then the generated documents, each with type, version, date, status and Download (DOCX), plus a pre-submission check (findings list). "Make again" regenerates. Placeholders the user must fill are counted ("3 fields to fill before you sign").
7. **Ask:** chat. The input shows "1 credit per question". Answers carry citations (page chips) that open the PDF viewer. A stop/abort control, and suggested questions ("What is the similar work requirement?", "Is there an MSE exemption on EMD?").

**PDF viewer:** a side sheet with the page image (via the authenticated endpoint, with highlight text), page navigation, and Esc to close.

**Processing view** (status `pending|processing`): step list Uploaded → Reading pages → Finding requirements → Ready, driven by the SSE/poll endpoint. The user may leave; the tender keeps processing.

**Error view:** the reason from the server, plus "Credits refunded" if the server says so, plus "Upload again".

### 3.9 Company `/company/:section`
- **Job:** keep the papers that prove eligibility, once, and reuse them for every tender.
- A completeness meter at the top: "Profile 60% complete · Eligibility checks need: turnover for 3 years, 1 completed work".
- Section nav (tabs; a select on mobile):
  1. **Details:** company name, business type, GSTIN (format-validated), PAN (validated), Udyam number, MSE yes/no, startup (DPIIT) yes/no, registered address, authorised signatory (name, designation), contact phone and email. Save button, with dirty-state warning on leave.
  2. **Finances:** a turnover row per financial year (FY label + ₹ amount, at least 3 rows, add row), net worth, solvency certificate amount, value of works in hand (for bid capacity). Each field has a glossary tip. Amounts are entered in ₹ with a lakh/crore live preview.
  3. **Completed works:** table (work name, client, value ₹, completed year, completion certificate attached?). Add/edit in a dialog, delete with confirm.
  4. **Documents:** a checklist grouped by category (Registration · Tax · Financial · Experience · Licences & certificates). Each row has status (Uploaded / Expiring / Missing), expiry date, and Upload / Replace / Delete.
  5. **Letterhead:** header and footer (text or image), used on generated forms. A preview.

### 3.10 Billing `/billing`
- Balance card: "240 credits", "≈ 6 tenders read", expiry of the oldest credits.
- What credits buy (the same table as Pricing).
- Buy credits: plan cards from `/api/plans` (price + GST, credits, validity). **Primary:** "Pay ₹X with UPI / card" (Razorpay).
- History: ledger table (date, what, credits ±, balance). Invoices: list with download/view.

### 3.11 Settings `/settings`
- Profile (name, email read-only), email notifications (deadline reminders, new matches, product news), appearance (Light / Dark / System), sign out of this device.

### 3.12 Errors and empty states (global)
- 404 page: "This page doesn't exist." + "Go to Today".
- Route error boundary: "Something went wrong on this page." + "Reload page" + request id if any.
- Session expired (401): the user goes to `/login?next=…` with a notice "Your session ended. Sign in again." A network error or 5xx **never** logs the user out.
- 402 insufficient credits: a dialog "You need 25 credits, you have 10." + "Buy credits".

---

## 4. Copy rules
- Sentence case everywhere. No ALL CAPS labels except portal acronyms (GeM, CPPP).
- Buttons say what happens: "Check eligibility", "Make bid file", "Download bid file", "Upload again". The toast after an action reuses the same verb ("Eligibility checked").
- **Credits are written "credits". Never "Cr".** Money is ₹ with Indian grouping: ₹4,85,000 · ₹4.85 L · ₹48.6 Cr (L/Cr only for amounts ≥ 1 lakh).
- Dates in IST, written "14 Dec, 3:00 pm". Countdown: "Closes in 3 days", "Closes today at 3:00 pm", "Closed 2 days ago".
- Never: "AI-powered", "10/10", "telemetry", "orchestration", "executive", "statutory suite", "Gemini thinking", fake percentages.
- Errors state what happened and the next step, without apologising.
- Glossary terms (tooltip + Hindi gloss): NIT, EMD, PBG / performance security, BOQ, corrigendum, L1, bid capacity, similar work, MSE exemption, DSC, Cover 1 / Cover 2, solvency, net worth, pre-bid meeting.

---

## 5. Design system

**Direction: "Stamp and ledger."**
- The visual vocabulary of an Indian government office (ruled ledgers, file tabs, rubber stamps) is rendered with modern restraint.
- The UI itself is quiet: cool paper surfaces, navy ink, thin rules.
- The one bold element is the **verdict stamp**: a double-ruled, slightly rotated mark in stamp-ink green, red or amber. It appears only where a decision is shown.
- Orange from the logo is reserved for **time** (deadlines ≤ 3 days, "closes today").

**Color tokens (light)**

| Token | Hex | Use |
|---|---|---|
| `--ink` | `#13213F` | body text |
| `--ink-2` | `#4A5672` | secondary text |
| `--ink-3` | `#7A859C` | tertiary / placeholders |
| `--paper` | `#FFFFFF` | surfaces |
| `--canvas` | `#EEF1F6` | app background |
| `--rule` | `#D9DEE8` | borders / ledger lines |
| `--navy` | `#0E3A8A` | primary actions, links, focus |
| `--navy-deep` | `#0A2A66` | primary hover, rail |
| `--saffron` | `#C94A06` | deadlines only |
| `--pass` | `#1C7C47` | meets / eligible |
| `--fail` | `#B42318` | falls short / closed |
| `--warn` | `#A15C07` | check needed / missing |

Dark theme: inverted surfaces (`--canvas #0B1222`, `--paper #121B30`, `--rule #26324D`, `--ink #E6EBF5`). Status hues are lightened for AA contrast.

**Type**
- Display / headings: **Anek Latin** (Ek Type, an Indian foundry; has a Devanagari sibling for Hindi), semi-condensed width, weights 600–700. The condensed headings evoke tender-notice typesetting.
- UI / body: **IBM Plex Sans**, 400/500/600, with tabular figures for money (`font-variant-numeric: tabular-nums`). IBM Plex Sans Devanagari will be used for Hindi later.
- Scale (1.2 minor third, base 15 px): 12.5 · 15 · 18 · 21.6 · 26 · 31 · 37. Body line-height 1.55, headings 1.15. Measure ≤ 72ch.

**Shape and space**
- 4 px grid. Radius: 6 px controls, 10 px panels, 999 px pills. Radius varies by hierarchy; it is not uniform.
- Panels are separated by 1 px rules, not shadows. The only shadow is on overlays (dialogs, sheets, menus).

**Components** (`src/ui/`): Button (primary / secondary / ghost / danger; sizes sm/md; `cost` prop renders "· 25 credits"), IconButton, Field + Input / Select / Textarea / Checkbox, Dialog and Sheet (focus trap, Esc, `aria-modal`), Tabs (URL-driven, arrow-key nav), Menu, Badge, VerdictStamp, Countdown, Money, Term (glossary tooltip), EmptyState, ErrorState, Skeleton, Toast (global provider), Table, Progress steps, Meter.

**Motion:** 150 ms ease-out on interactions only. The one orchestrated moment is the verdict stamp "landing" (scale 1.08 → 1, 180 ms) when an eligibility result first appears. All motion respects `prefers-reduced-motion`.

**Accessibility floor:** WCAG AA contrast, every input labelled, focus visible (2 px navy outline, 2 px offset), keyboard-operable everything, `aria-live` for processing progress and toasts, targets ≥ 40 px on touch.

---

## 6. Engineering rules for the rework
- Routes are lazy (`React.lazy`) with an error boundary per route. The admin chunk is separate.
- Server state goes through **TanStack Query** hooks in `src/data/` (`useTenders`, `useTender`, `useCompliance`, `useVault`, `useCredits`, …). There is no global god-context. Credits are refetched after any paid action.
- `api.js` throws an `ApiError {status, code, message, detail}`. A 402 opens the "Not enough credits" dialog. A 401 alone signs the user out.
- Formatting helpers live in `src/lib/format.js` (`formatINR`, `formatINRShort`, `formatDateTimeIST`, `closingInfo`) and glossary text in `src/lib/glossary.js`.
- No hex colours or inline style objects in new JSX. Use CSS classes from `src/ui/ui.css` and the page CSS files.
- Old pages, `src/pages/archive/`, mock data, glow/"thinking" components and the client-side credit logic are deleted once the replacements ship.
