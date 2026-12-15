# 01 — Market and Product Audit

**Date:** 2026-12-15 · **Branch:** `ui-ux-rework` (working tree incl. uncommitted) · **Scope:** who pays, what they pay for, what BidBharo ships today, what is missing, and whether the credit price matches the value.

**Evidence base.** Code read in this audit (every claim cites `path:line`, paths relative to the repo root). Market facts come from vendor pages and official PDFs fetched on 2026-12-15. Facts marked **[U]** could not be verified today. Facts marked **[I]** are inferences.

**FX used:** ₹92.2/USD spot (2026-12-15). Costs are budgeted at ₹95/USD for headroom.

**Companion docs:** [00 scorecard](00-EXECUTIVE-SCORECARD.md) · [02 AI pipeline](02-AI-PIPELINE-AND-MODEL-ARCHITECTURE.md) · [03 UI/UX](03-UI-UX-AND-PRODUCT-REPRESENTATION-AUDIT.md) · [PLAN-2](plans/PLAN-2-PRODUCT-FEATURES-AND-VALUE-UPGRADE.md).

---

## 0. Verdict

BidBharo sells the right product shape: pay per tender decision, with proof. It does not yet deliver the decision.

- **The read is incomplete.** Extraction looks at a 20-page keyword sieve of a 120-250 page pack (`backend/app/services/ingestion.py:372-376`). Groq truncates the answer to 2,048 tokens (`backend/app/services/llm_router.py:689-690`), which leaves room for only 2-4 requirements.
- **The eligibility verdict can be wrong in both directions.**
  - Requirements are routed by title substrings: "pan" matches inside "company" (`backend/app/api/compliance.py:494`).
  - Thresholds are hardcoded, and the NIT's own threshold is ignored (`compliance.py:386`).
  - Units are scaled twice (`compliance.py:318-319`).
  - The MSE EMD rule contradicts itself between the matrix and the final check (`backend/app/services/procurement_math.py:280-282` vs `:478-485`).
- **The bid file is generic.** Its narratives get only the title, reference and value (`backend/app/services/bid_compiler.py:366-370`). The final check flags the bidder's own experience table as a "commercial leak" (`procurement_math.py:528-571`, verified by running it).
- **The price is too low to fund a full-document pipeline and too low to signal seriousness.** A full tender costs ₹56-169 ex-GST across the packs. Done properly (see §6), the AI cost is about ₹48 per tender. On the ₹999 pack, gross margin is 14%, and negative once free re-runs are counted.

**What BidBharo must win on:** turning an 80-250 page NIT/ITB/GCC/SCC/BOQ/corrigendum pack into a Go/No-Go decision nobody can dispute. Every line cites a page, and every number is checked against the quoted text. Then it must turn that decision into a submission-ready Cover-1/Cover-2 pack. No Indian competitor verifiably does both today. Several claim to (§2).

**Market & product readiness: 4/10.** The positioning is right and the trust rules are right. The core value (verdict accuracy) is not yet defensible.

---

## 1. Indian tender market and ICP deep dive

### 1.1 Market size (from A5, sources Sep-Dec 2026)

| Metric | Value | Status |
|---|---|---|
| Public procurement share of GDP | 20-22% (PIB) | V (A5) |
| GeM GMV FY2025-26 | ≈ ₹5.03 L Cr (−7.4% YoY) | V (A5) |
| MSEs on GeM FY26 | 68% of orders, 47.1% of GMV | V (A5) |
| MSE procurement by CPSEs/ministries FY2023-24 | ₹82,630 Cr (36.06%) vs 25% target | V (PIB) |
| CPPP tenders | ~1.77 L in one month (Mar 2025), so ~15-20 L/yr | I |
| Live tenders across portals | 1.84-1.87 L (ITR, 2,856 sites) | V (A6) |
| Udyam registrations | 10.37 Cr | V (A5) |
| Serviceable market (A5's own estimate) | ₹200-250 Cr ARR | U |

### 1.2 ICP (a): works and civil contractors (CPWD, state PWD, NHAI/MoRTH, MES, municipal, state e-Proc on GePNIC/NIC)

**Who:** a proprietor or partnership firm, class II-V enlisted, turnover ₹2-100 Cr, 5-60 staff. One "tender person" (often the owner's relative, or a hired diploma engineer) does discovery, reading, papers and DSC upload. The firm bids 4-20 tenders a month and wins 10-20% of them.

**A real week:**

| Day / step | What the tender person does | Time today | Where money is lost |
|---|---|---|---|
| Discovery | Scans 3-6 state portals plus CPPP and an aggregator alert (BidAssist / TenderTiger / Tender247) every morning. Filters by district, class, value band. | 45-90 min/day | Misses a tender on a portal nobody watched; misses a corrigendum that extended the date or relaxed criteria. |
| Download pack | GePNIC: CAPTCHA, one zip per tender. NIT (2-6 pp), ITB/PQ (10-20 pp), GCC (30-60 pp), SCC (10-20 pp), technical specs (20-80 pp), SoQ/BOQ (.xls + PDF), forms (10-20 pp), drawings, 0-4 corrigenda. **80-250 pages total.** | 15-30 min | Works on a stale pack when a corrigendum lands later. |
| Eligibility read | Hunts the PQ: enlistment class, similar work (3×40/2×50/1×80 per DoE Works Manual 2025 §3.9.1(b), or 40/60/80 in CPWD NITs [U]), 7-year window, **simple 7%/yr** update, average turnover (last 3 FY), bid capacity `A×M×N − B` (M usually 1.5; some state NITs use 2), solvency, net worth, key personnel, machinery, JV allowed or not. | 1-3 h/tender | **Single biggest loss.** Disqualified at technical opening for one missed clause (e.g. "similar work = RCC framed building ≥ G+3"). EMD is locked for 30-90 days and the bid-prep cost (₹5k-50k) is sunk. |
| EMD / BG | 2-5% of the estimate (GFR 170(i)). BG above ₹5 L, valid 45 days beyond bid validity. Or a Bid Securing Declaration. MSE EMD exemption is **not automatic for works**: the Works Manual §5.1.1(5) names DPIIT startups, not MSEs. | 1 bank visit | Wrong BG validity, wrong beneficiary or wrong format, so the bid is rejected. Money is locked across 10-30 live bids (working capital). |
| Papers | Collects GST, PAN, enlistment certificate, ITR/CA turnover certificates, work-done certificates, solvency, affidavits on stamp paper, undertakings in the NIT's exact annexure format. | 2-6 h | Expired solvency or enlistment on the closing date; a missing notarised affidavit. |
| BOQ / price | Fills the .xls BoQ (GePNIC protected sheet) with rates; checks against SoR/DSR plus market. | 2-8 h | Unbalanced or front-loaded rates; quantity errors; items not in the specs. |
| Upload | DSC Class 3 (sign + encrypt). Cover-1 (technical) and Cover-2 (financial). The last 2 hours before close are panic hours. | 1-3 h | Price leaked into Cover-1 means outright rejection. Portal outage on the closing day. |
| After | Tracks the opening; logs L1 and rank; chases the EMD refund (30 days of award per the Works Manual) and the PBG release after DLP. | ongoing | EMD/BG never chased; PBG forgotten. |

**High-cost failure modes BidBharo must prevent, ranked by ₹ at risk:**
1. Technical disqualification for a missed or misread PQ clause. Loss: bid cost plus opportunity cost plus EMD locked.
2. Missed corrigendum: a date extension, a changed BOQ or relaxed criteria. Loss: a wasted bid or a missed chance.
3. Wrong EMD form, amount or validity, or assuming an MSE exemption that does not apply to works.
4. Price disclosed in Cover-1.
5. Expired document on the closing date.
6. BOQ arithmetic or unit errors in the financial bid. On a ₹5 Cr work, a 1% error is ₹5 L.

**What they will pay for:** "Can I bid? Show me the clause." in under 5 minutes, and "Everything in the right format, nothing missing" before the closing day. They will not pay for prose, scores, voice briefings or Monte Carlo charts.

### 1.3 ICP (b): goods and services suppliers (GeM bids/RA, CPPP, PSU e-procurement)

**Who:** MSE manufacturer or trader, often an OEM's authorised dealer. Bids 20-100 GeM bids a month, at low ticket sizes (₹1-50 L) and high volume.

**Workflow and failure modes:**

| Step | Specifics | Failure mode |
|---|---|---|
| Discovery | GeM bid listings by category; ATC (additional terms) PDFs vary wildly. | Missing bids in adjacent categories. |
| Eligibility | Past performance (often 80% of the bid quantity, in one of the last 3 years) [U: varies per bid], OEM authorisation, turnover, MII class, MSE status, Startup status. | Missing OEM authorisation format; wrong MII declaration. |
| Preferences | **MSE:** EMD and tender-fee exempt (GFR 170(i), Goods Manual 2024 ch.1 para 4(a)). **L1+15% price match for up to 25% of the quantity** (Goods Manual para 5(c)). Micro and Small only, not Medium. PBG not exempt. **MII:** Class-I ≥50% local content, Class-II ≥20%, purchase-preference margin 20%, procurement <₹5 L exempt, auditor/CA certificate >₹10 Cr (PPP-MII Order rev. 19.07.2024). **Startup (DPIIT):** prior turnover and experience relaxed (GFR 173(i), "normally has to be ensured"); bid-security exempt. | The supplier doesn't know they qualify for a price match; misdeclares MII class (debarment risk); claims an MSE exemption as a "Medium" enterprise. |
| ATC traps | Buyer-added clauses: local office, specific certifications, Make, extended warranty. | Bid rejected or reverse auction lost on ATC non-compliance. |
| BSD | A Bid Securing Declaration instead of EMD in many GeM bids. | Breach leads to suspension (GFR 170(iii)). |

**What they will pay for:** a fast per-bid eligibility and ATC trap check, a preference calculator ("Can I price-match? Class-I or Class-II?"), and auto-filled declarations. The ticket size makes per-bid price sensitive: a ₹49-₹99 anchor (TenderIQ ₹49+GST) is what this segment compares against.

### 1.4 ICP (c): tender consultants (5-20 client companies)

**Who:** 1-10 person consultancies running bids for contractors who lack an in-house tender desk. They charge ₹1,500-5,000 per GeM bid, retainers of ₹5k-75k/month, and pre-bid fees of ₹75k-3L (A5).

**Daily reality:** 10-40 live bids across clients. One master spreadsheet per client (papers, expiry dates, EMDs). WhatsApp groups per client. A DSC for every client, kept on a dongle.

**Failure modes:**
- Wrong client's papers in a bid (a confidentiality and integrity issue).
- One person's leave freezes everything.
- Expiry tracking is manual across 20 companies.

**What they will pay for:**
- A multi-company workspace: one login, a switcher, and per-client vaults with expiry.
- A cross-client deadline board.
- Bulk Go/No-Go triage ("Which of my 12 clients can bid this?").
- Team seats with roles.
- White-labelable outputs: letterhead per client already exists (`src/screens/company/Letterhead.jsx`).

This is the highest-LTV segment and the one BidBharo cannot serve today: one user per tenant (`backend/app/api/admin.py:254-255` assumes a single user), no memberships, no company switcher.

---

## 2. Competitive gap analysis

### 2.1 Feature matrix (Y = verified on the vendor page, C = claimed in marketing only, — = not offered, [U] = not checked today)

| Capability | BidAssist | TenderDetail | TenderTiger | Tender247 / tender247.ai | TendersOnTime | Bid India | GeM native (GeMAI) / CPPP | TenderIQ | TenderFlow Pro | TendifyAI | TenderDekho | Grovia | Tender Sahayak | **BidBharo today** |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Multi-portal discovery + alerts | Y (WhatsApp+email) | Y | Y | Y | Y [U] | [U] | CPPP list only | Y | C | C | Y | C | C | Y (ITR feed, saved searches, 07:30 digest; digest silently off for default signups, see 04) |
| AI NIT summary | C "AI insights" | Y (Premium) | — | C | [U] | [U] | — (GeMAI = help bot, 10 languages) | Y | C | C | C | C | C | Y (20-page sieve) |
| Eligibility vs company profile | C | — | — | C "check eligibility with AI" | — | [U] | — | C "Can I bid?" | C "against GFR 2017" | C | — | C evidence-linked PASS/FAIL | C | Y deterministic, but wrong rules (§3) |
| Clause/page citation, verified against the page | — | — | — | — | — | — | — | [U] | [U] | [U] | — | C "evidence-linked" | — | **Y: exact-substring verify, `backend/app/services/citations.py:66-85`** (differentiator, partially built) |
| Corrigendum tracking | Y alerts | Y | — | Y | Y [U] | [U] | portal only | [U] | — | [U] | [U] | C diff + re-score | — | Partial: detector on uploaded corrigenda; no watch; never alerts (§3) |
| BOQ extraction/analysis | — | — | BOQ leads ₹1,000/mo | [U] | — | [U] | — | — | C extractor + tax validator | [U] | — | C BOQ build-up | — | Weak: fixed-column .xlsx only (§3) |
| MSE/Startup/MII preference engine | — | — | — | — | — | [U] | — | C "relaxations" | C | [U] | — | [U] | C GFR 170/173 representation drafter | Contradictory MSE rule; MII absent |
| Pre-bid query generator | — | — | — | — | — | [U] | — | — | C | [U] | — | [U] | C | Stub template (`backend/app/api/compliance.py:670-716`) |
| Bid document generation | — | — | — | C "AI drafts" | — | [U] | — | — | C technical bid writer | C | — | C | C | Y DOCX, generic narratives |
| Award / L1 / competitor intelligence | — | Y (AI bid predictor, probable bidders) | results leads | Y | Y | [U] | — | C "who won before" | — | — | Y (winner, price, bidder count) | — | C L1 insights | Only the user's own win/loss log (`src/screens/shared/TenderBits.jsx:18-120`) |
| EMD/BG ledger + refunds | — | — | — | C BMS | — | [U] | — | — | — | — | — | — | — | **Y** (`src/screens/Instruments.jsx`, reminders) |
| Hindi / regional | — | — | — | — | — | [U] | Y 10 languages | — | — | — | — | — | Y 5 languages | Glossary Hindi gloss only |
| Team / consultant multi-company | Y seats | Y (2-5 email IDs) | — | Y | — | [U] | — | Y Enterprise | Y | Y | — | Y | — | — |
| Pricing | ₹5,000-14,000 / 2 yrs; **₹299/tender** PAYG | hidden (was ₹2,999-18,880/yr Sep 2026) [U] | ₹1,000/mo | sales-led [U] | ₹2,500-9,000/yr [U] | [U] | free | **₹49+GST/tender**; ₹4,999-23,999/yr | single pass ₹599; ₹6,999-15,999/mo | free; ₹6,999/mo | ₹12-24k/yr | ₹3,999-14,999/mo [U] | ₹999-4,999/mo [U] | ₹199-999 packs; full tender ₹67-199 |

Sources: r-market.md §2d (BidAssist, TenderDetail, TenderTiger, TenderIQ, TenderFlow, TendifyAI, TenderDekho verified today; Tender247, TendersOnTime and BidsInfo blocked by Cloudflare, so A5 figures stand [U]; Bid India not re-checked [U]).

### 2.2 Honest read

- **Discovery is a commodity.** Aggregators own it at ₹2,400-20,000 a year, with 10+ years of data and WhatsApp alerts. BidBharo depends on a 2.5-week-old ITR API (A6: domain registered 2026-11-29). **Do not compete on discovery.** Keep it as the free hook into a paid read (business rule "Discovery pre-qualification stays free").
- **"AI summary" is a commodity too.** TenderIQ sells "Can I bid? + red flags + who won before" at **₹49+GST**, and TendifyAI gives it away free. A summary cannot carry a ₹100+ price.
- **Everyone *claims* eligibility; nobody *proves* it.** No competitor page shows exact-quote verification against the page with a page link. BidBharo already has that primitive: `verify()` (`backend/app/services/citations.py:66-85`), `citation_status` on requirements (migration `0004_citation_status`), and a page-image endpoint with highlighting (`src/screens/tender/PdfSheet.jsx:16-31`). **This is the only defensible wedge, and it is half-built.**
- **Where incumbents are structurally weak:** reading the whole 80-250 page pack (they summarise the NIT front pages), works-specific PQ math (similar work, bid capacity, 7%/yr updating), Cover-1 leak checks, the EMD/BG lifecycle, and corrigendum impact on *your* eligibility, not just "a corrigendum was published".

### 2.3 Where BidBharo must win (and how to prove it)

| Battleground | Win condition | Proof metric (gate in MASTER roadmap) |
|---|---|---|
| Whole-pack reading | Every PQ clause found in 80-250 page packs, including scanned pages | Field recall ≥ 0.90 on a 30-pack gold set (S2 gate) |
| Indisputable verdict | Every requirement row shows quote + page + verified status; numbers checked against the quote | Citation verified rate ≥ 0.85; numeric value-in-snippet check 100% for money/percent fields |
| Correct Indian rules | Thresholds from the NIT; authority defaults flagged "assumed"; MSE/Startup/MII rules per GFR, Goods/Works Manuals and PPP-MII | 0 contradictions between eligibility and final check (unit test) |
| Corrigendum impact | "Closing date moved 12 Jan → 19 Jan; your similar-work gap is now closed" within 24 h of publication for imported tenders | Alert latency p95 < 24 h (ITR `last_changed` poll) |
| Submission-ready pack | Cover-1/Cover-2 split, every annexure in the NIT's own format, fields-to-fill count, no false leak flags | Final check false-positive rate 0 on the gold set |
| Speed | First useful insight < 60 s; full read p50 ≤ 90 s at 120 pages | S2 gate |

---

## 3. Feature depth audit: everything that ships today

Verdict key: **KEEP** = real contractor value, works. **FIX** = real value, broken or shallow. **KILL** = AI-demo fluff; remove code and routes.

### 3.1 Core paid stages

| Feature | Where | Value to a contractor | What is wrong | Verdict |
|---|---|---|---|---|
| Upload and read (15 credits; first per IST day free) | `backend/app/api/tenders.py:210-255`, charge at `:237`; pipeline `backend/app/services/ingestion.py:1199-1333` | Core | 20-page sieve (`ingestion.py:372-376`); Groq 2,048 cap (`llm_router.py:689-690`); no schema validation (`ingestion.py:773-775`); defaults shown as facts, e.g. bid validity 120 days and DLP 12 months (`ingestion.py:720-721`); tables discarded (`:487-492`); fully scanned NITs rejected (`:308-309`); categories from filename, which can mark the whole tender invalid (`backend/app/api/tenders.py:118-129`, `ingestion.py:316-342`); re-ingest duplicates rows (`ingestion.py:959-992`) | **FIX** (PLAN-1 S0/S2) |
| Overview (facts, risks, dates, money) | `src/screens/tender/OverviewTab.jsx:43-121` | High | Never lists the eligibility criteria the user just paid to extract (`OverviewTab.jsx:43-121` vs `t.requirements` loaded at `src/data/tender.js:59`); risk pages bypass citation status (`:63-68`) | **FIX** |
| Eligibility verdict (25 credits) | `backend/app/api/compliance.py:640-667` → `evaluate_compliance_for_tenant` `:327-637` | Highest | Title-substring routing (`"pan"` ⊂ "company", `:494`); similar work ignores the extracted threshold (`:386`) and has no 7-year window or nature match, with 10% compound inflation (`procurement_math.py:65-149`, DoE says simple 7%); unit double-scaling (`compliance.py:318-319`); invented 40% turnover fallback (`:412`); trusts unverified AI facts (`:216-217`) and unverified citations (`:345-352`); charges on unready tenders (`:652-656`) | **FIX** (S0 rules; S4 engine) |
| Eligibility UI | `src/screens/tender/EligibilityTab.jsx` | Highest | Best screen in the app (8/10, r-frontend §2). "Verified" tag shows unconditionally (`EligibilityTab.jsx:94`); mobile hides Required/You-have (`src/screens/tender/tender.css:155-157`) | **KEEP + FIX** |
| Pre-bid queries | `backend/app/api/compliance.py:670-716`; UI draft in `EligibilityTab.jsx:226-236`; `usePreBidQueries` unused (`src/data/hooks.js:159-161`) | High (pre-bid meetings decide relaxations) | Template text: "Request clarification / relaxation to allow broader competitive participation." for every row (`compliance.py:700-703`); no DOCX/CSV; no NIT clause numbers (`clause_ref` usually NULL) | **FIX** (S4, §4.4) |
| Bid file (60 credits) | `backend/app/api/generation.py:42-238`; `backend/app/services/bid_compiler.py` | High if specific | Narratives get title/ref/value only (`bid_compiler.py:366-370`); forced IS/IRC/MoRTH citations (`:387`); highway QC defaults for any work (`:406`); 3 sequential LLM calls inside the HTTP request (`generation.py:153-160,191`); no annexure mapping to the NIT's formats; no Cover split; experience table mis-flagged as a leak | **FIX** (S4, §4.5) |
| Final check (included in bid file) | `backend/app/api/generation.py:272-354` → `run_two_layer_audit` `bid_compiler.py:595-738` | High | Leak false positives on "₹ 12.50 Cr" in the experience table and on "Stamp Paper of ₹100/-" (verified); `is_msme=True` hardcoded (`bid_compiler.py:673`); reads a nonexistent `tender.category` (`:668`); free-text LLM audit over the first 40 requirements (`:688-703`); result not saved in the UI (`src/data/hooks.js:155-157`) | **FIX** |
| Ask / Q&A (1 credit) | `backend/app/api/rag.py:37-152`; `backend/app/services/rag_hybrid.py:93-234` | Medium | "Hybrid" search is vector-only: `search_vector` is never populated (`backend/app/models/models.py:343`); 280-chunk cap (`ingestion.py:935-937`); answer citations unverified; no streaming (`src/screens/tender/AskTab.jsx`) | **FIX**; pricing change (§6) |
| BOQ view/export | `backend/app/api/boq.py:26-55`; `ingestion.py:568-602`; `src/screens/tender/BoqTab.jsx` | High for works | Fixed column map (`ingestion.py:582-598`); header skip of row 1 only (`:561`); subtotal rows summed (`api/boq.py:39-50`); `item_no` sorted as a string; no BOQ from SoQ pages in the PDF | **FIX** (S3, §4.2) |
| Corrigendum detection/apply | `backend/app/services/corrigendum_detector.py:52-145`; `backend/app/api/corrigendum.py:24-107`; `src/screens/tender/ChangesTab.jsx` | Very high | Routed by filename (`tenders.py:121-122`); 60% bag-of-words grounding lets number errors pass (`corrigendum_detector.py:32-37`); apply supersedes the requirement without inserting its replacement (`api/corrigendum.py:77-84`); `closing_at`/EMD never updated; no watch, no alert (`send_corrigendum_alert` never called, see 04); `calculate_corrigendum_impact` unused (`procurement_math.py:589-645`) | **FIX** (S3, §4.1) |

### 3.2 Free and supporting features

| Feature | Where | Verdict | Note |
|---|---|---|---|
| Discovery feed + free estimate verdict | `backend/app/api/discovery.py:199-340`; `src/screens/Find.jsx` | **KEEP + FIX** | Right hook. Fix: free shortlist without paying 15 credits (`src/screens/Find.jsx:244`; PLAN-2 C4); a personalised Today feed (`src/screens/Today.jsx:197` hardcodes `works`); state list incomplete (`Find.jsx:12-17`). |
| Saved searches + 07:30 digest | `backend/app/services/alerts.py:172-236` | **FIX** | Silently off for default signups: one bundled consent box controls it (`backend/app/api/auth.py:555-557`, `alerts.py:187-188`). See 04. |
| EMD/BG ledger + refund-due + reminders | `backend/app/api/instruments.py`; `backend/app/services/reminders.py:47-133` | **KEEP** | Unique among competitors. Fix the exact-day reminder misses and the 255-char crash (04). |
| Win/loss + L1 gap | `src/screens/shared/TenderBits.jsx:18-120` | **KEEP** | Seed of the award-intelligence moat. |
| Company vault (details, finances, works, documents, letterhead) | `backend/app/api/company.py`; `src/screens/company/*` | **KEEP + FIX** | Strong UI (8/10). Fix: unverified AI facts feed eligibility (`compliance.py:216-217`); projects have no completion month or nature tags; no JV share; old-bid autofill imports "experience" from requirement sections (`api/company.py:826-897`); hardcoded confidences 0.85/0.90/0.88 (`:851,867,889`). |
| Guest trial (`/try`) | `backend/app/api/trial.py:278-323`; `src/screens/public/Try.jsx` | **FIX** | Sends only the first 8,000 chars (`trial.py:286`). Invents a `compliance_score` "for a typical mid-size contractor" (`:293`): kill that field. Reuse the real read pipeline with the cache instead. |
| Readiness score | `ingestion.py:1048-1061` | **FIX** | `completeness − red_flags×5`. Meaningless to a contractor. Replace with the Go/No-Go brief (§4.7). |

### 3.3 Experimental "AI theater" (all gated 410 in prod by `enable_experimental_ai`, `backend/app/api/advanced_ai.py:33-49`)

| Feature | Where | What it actually does | Verdict |
|---|---|---|---|
| Swarm review (4 lenses + arbiter) | `backend/app/services/swarm_review.py:158-416`; route `api/advanced_ai.py:69` | 5 LLM calls over truncated inputs (reqs[:20], BOQ[:15]). Asserts disputed law: "civil works do NOT permit MSME EMD exemption" (`swarm_review.py:143`). Filters on categories extraction never emits (`:132`). | **KILL.** Replace with `bidpack.review` (one structured critic, PLAN-1). |
| Mock evaluation committee | `backend/app/services/mock_committee.py:94-119`; route `:117` | Role-play; returns a **canned fabricated question** on any error (`mock_committee.py:111-119`). | **KILL** |
| Clause precedence graph | `backend/app/services/clause_graph.py:60-132`; route `:176` | Keyword sort plus an invented "CPWD Manual Section 14.1 and Supreme Court" rule string (`clause_graph.py:129-132`). | **KILL.** Replace with deterministic cross-clause conflict detection in `verify.critic` (PLAN-1). |
| Voice briefing | `backend/app/services/voice_briefing.py:36-60`; route `:145` | f-string script, no audio, no LLM. | **KILL** (revisit as a Hindi WhatsApp voice note in Phase 3). |
| Visual drawing detector | `backend/app/services/visual_drawing_detector.py:84-122` | Imports the router, never calls it; returns a default "Structural Steel, RCC" (`:119-120`). | **KILL** |
| Monte Carlo price-to-win | `backend/app/services/monte_carlo_ptw.py:67-80`; route `:87` | `np.random.normal` competitor discounts with user-supplied mean/std. No award data behind it. | **KILL** until real L1 data exists (Phase 3 award intelligence). Then rebuild on observed L1 gaps per authority. |

**Action:** delete these 6 services, their routes in `backend/app/api/advanced_ai.py`, the `enable_experimental_ai` flag and their tests in one PR (PLAN-2 Task A0). Dead code with fabricated legal claims is a liability in a sale.

---

## 4. Missing high-value capabilities: specs

Each spec names the pipeline stage keys from [02](02-AI-PIPELINE-AND-MODEL-ARCHITECTURE.md) and the migration from the MASTER numbering.

### 4.1 Corrigendum diffing and impact alerts (S3, migration `0010_corrigendum_watch`)

**User promise:** "If anything changes in a tender you're tracking, you'll know within a day: what changed, which clause, and what it does to your eligibility and dates."

**Detection (three sources):**
1. **Upload.** The content-based classifier decides `is_corrigendum`, not the filename. Corrigendum signals already exist in `backend/app/services/document_classifier.py:153-163` but are unused for this. Signals: "Corrigendum", "Addendum", "Amendment No.", "शुद्धिपत्र", a reference to the original NIT number, and "extended up to".
2. **Watch.** For tenders imported from discovery (`tenders.summary_jsonb->>'itr_irn'`, `backend/app/api/discovery.py:298,323-324`), a daily job `corrigendum_watch` calls the ITR tender detail and compares `last_changed` and the `corrigenda` count. ITR has no webhooks and no `changed_since` (A6). Cost: ₹0.50 per call × tracked open tenders. Budget cap `corrigendum_watch.max_calls_per_day` = 2,000 (₹1,000/day).
3. **Manual.** "Add corrigendum" on the Changes tab.

**Diff (stage `corrigendum.diff`):**
- Field-level diff over a closed list: `closing_at`, `opening_at`, `prebid_at`, `emd_inr`, `tender_fee_inr`, `estimated_value_inr`, `completion_period_days`, `bid_validity_days`, each requirement (by `requirement_id` or "new"), BOQ item qty/description, and a "documents added/removed" list.
- The LLM output must quote `old_text` and `new_text` verbatim. Grounding = exact-substring verification via `citations.verify` on both documents, **plus** the parsed number/date must occur in the quote. Replace the 60% bag-of-words rule (`corrigendum_detector.py:32-37`).
- The detector waits for the parent NIT extraction (job dependency, `run_after` the NIT job) so changes link to requirement IDs.

**Apply:**
- **Automatic for dates and money**, with history: a `tender_field_history` row holding old/new, source document, page and quote.
- **One-click for requirements:** apply inserts a replacement `tender_requirements` row (`supersedes_id`), marks the old row superseded, and re-runs eligibility for free (re-run rule).

**Impact (deterministic):** for every paid tender, re-evaluate and compare verdicts.
- Severity levels:
  - `critical`: verdict flips, closing date moves earlier, or EMD rises by more than 20%.
  - `high`: a new requirement, a changed threshold, or a BOQ quantity change greater than 10% on any top-20 value item.
  - `info`: everything else.

**Alerts:** in-app notification (kind `corrigendum`, dedupe `corri:{tender_id}:{doc_sha}`) and email `alert_corrigendum` (PLAN-4). The Changes tab shows a Was/Now diff with page chips on both sides, "affects these eligibility rows", and a header badge when the closing date changed.

**Credits:** a corrigendum re-analysis is a **free re-run of read** on a paid tender. For an unpaid tender, the watch alert is free and the analysis needs a read (15).

### 4.2 BOQ risk and abnormality analyzer (S3, migration `0011_boq_analysis`)

**Parsing v2:**
- **GePNIC/CPPP .xls/.xlsx:** detect the header band by scanning the first 30 rows for a row with ≥3 of {"Sl", "Item", "Description", "Unit", "Qty|Quantity", "Rate", "Amount"} in any language variant. Support 2-3 row merged headers. Map columns by header text, not position (today fixed at `ingestion.py:582-598`).
- Skip protection/macro rows and "in words" columns. Detect `is_subtotal` rows by: no qty, description matching /total|sub-total|carried over|b\/f|c\/f/i, or an amount equal to the sum of the preceding rows. Keep `sheet` and `row_ref` (e.g. `BoQ1!B47`). Formula cells with no cached value are flagged, not dropped.
- **SoQ pages inside the PDF:** use `PageIR.tables` from PyMuPDF `find_tables` (today computed and discarded, `ingestion.py:487-492`). Pages are routed by the triage section map (PLAN-1, `scope_boq` section). Fallback: the `extract.scope_boq` LLM, with row-level page citations.

**Abnormality rules (deterministic first, LLM second):**

| Rule | Logic | Severity |
|---|---|---|
| Unit mismatch | Unit inconsistent with the description class ("RCC M25 … in kg"; "Excavation … in Nos") via a 120-entry unit lexicon per CPWD DSR chapter | high |
| Missing spec | BOQ description references a spec clause/IS code absent from the specs section, or the item has no matching spec paragraph (`boq.review` matches item→spec via FTS) | medium |
| Items not in specs | Specs mention an item class absent from the BOQ (scope gap; possible extra item or variation) | medium |
| Quantity outlier | Qty > P99 for that item class relative to the work's estimated value (needs the award dataset later; v1 uses ratio-to-total-amount > 25% for a single non-lump-sum item) | medium |
| Freak rate (when the department publishes estimated rates) | Rate deviates > ±30% from the DSR/SoR rate for the same code (DSR table import is Phase 3 [U]); v1 flags only when the BOQ lists both estimated rate and amount and `qty × rate ≠ amount` (±1%) | high |
| Arithmetic | Sum of item amounts ≠ printed total; subtotal mismatch | high |
| Lump-sum or provisional items | "LS", "PS", "prov. sum" counted and totalled (cash-flow risk) | info |
| Duplicates | Same description and unit twice with different quantities | medium |

**Output:** a `boq_findings` table and a BOQ tab with filter chips (High/Medium/Info) and a row-level page/sheet citation. Excel export with a "Findings" sheet.

**Credits:** BOQ extraction and the findings are inside **read** (15). A rate-sanity report against the user's own rates (when they paste rates into the export) is inside **bid file** (60).

### 4.3 MSE / Startup / MII exemption and preference engine (S4, migration `0013_company_profile_v2`)

**Inputs (structured profile, today free-text facts):**
- `msme_category ∈ {micro, small, medium, none}`, `udyam_no`, `udyam_valid_until`
- `social_category ∈ {sc_st, women, none}` (for the 4%/3% sub-targets: informational)
- `dpiit_startup_no`, `dpiit_valid_until`
- `mii_local_content_pct` per product line
- `states_of_interest text[]`, `contractor_enlistments jsonb` (`[{authority, class, valid_until, category: civil|electrical|…}]`)

**Rules (each rule returns `{applies: yes|no|depends_on_nit, basis: "GFR 170(i)"…, nit_clause: requirement_id|null, effect}`):**

| Rule | Logic |
|---|---|
| R1 EMD exemption (MSE) | `msme_category ∈ {micro, small}` AND tender type ∈ {goods, services} → `applies=yes` (GFR 170(i)), **unless** the NIT clause says otherwise. Works → `depends_on_nit`: show the NIT's EMD clause; never assume (Works Manual §5.1.1(5) names DPIIT startups, not MSEs). Medium → `no`. |
| R2 Tender fee exemption (MSE) | Same as R1 (Goods Manual §5.2.1 / GFR 161(v)). |
| R3 PBG not exempt | Always `no` for MSE (Goods Manual ch.1 para 4(a)). Show it explicitly: it is a common misconception. |
| R4 L1+15% price match | Goods/services, MSE, `L1 is not MSE`. Quote within L1+15% → may supply up to 25% of the quantity at L1, split proportionately among matching MSEs (Goods Manual para 5(c)). Output: "Price-match band: ₹X-₹1.15X". Needs L1 after opening; pre-bid it states eligibility only. |
| R5 Startup relaxation | DPIIT valid on the closing date: prior turnover and experience "normally has to be ensured" relaxed (GFR 173(i), Goods Manual 2024), except safety/health/security items with justification; applicable to works as well. Effect: mark turnover/experience rows `RELAXATION_AVAILABLE` with a "confirm in NIT" note. Bid security exempt (GFR 170(i), Works Manual §5.1.1(5)). |
| R6 MII class | `local_content_pct ≥ 50` → Class-I; `≥ 20` → Class-II; else non-local. Procurement < ₹5 L is exempt from the Order. Above ₹10 Cr, an auditor/CA certificate is required (self-cert below). Margin of purchase preference 20%. If the NIT restricts to Class-I only, Class-II is NOT_ELIGIBLE. |
| R7 MII purchase preference | Divisible: if L1 is not Class-I, the lowest Class-I within 20% may match L1 for 50% of the quantity. Non-divisible: the whole order. |
| R8 Document validity | Udyam/DPIIT/enlistment `valid_until ≥ closing_at` (corrigendum-updated). |

**Kill the contradiction:** delete the MSE branch in `check_bank_guarantee_and_emd` (`procurement_math.py:475-485`) and the hardcoded `is_msme=True` (`bid_compiler.py:673`). Both eligibility and the final check call one function, `preferences.evaluate(tender, profile) -> list[PreferenceResult]`. A unit test asserts the two stages agree.

### 4.4 JV / consortium eligibility math (S4)

**Extraction** (`extract.qualification`, PLAN-1) captures:
- `jv_allowed`
- `max_members`
- `lead_min_share_pct`
- `member_min_share_pct`
- how each criterion is assessed: `aggregate`, `lead_only`, `each_member_pro_rata` or `any_member`
- `lead_must_meet_pct`, e.g. "lead partner shall meet 50% of each criterion"

**No invented thresholds.** Delete the hardcoded 50/25/40/50/20 values in `procurement_math.py:332-429`. Where the NIT is silent: `UNVERIFIED` + "NIT does not define JV assessment, ask in pre-bid" (and auto-add a pre-bid query).

**Computation:** given `jv_partners` (company profile v2: name, PAN, share %, turnover by FY, works list), evaluate each criterion per the extracted assessment rule. Output: a per-member table plus an aggregate verdict, and "shortfall ₹X on lead partner turnover".

### 4.5 Pre-bid query generator (S4, migration `0012_prebid_bidpack`, stage `bidpack.prebid`; included in **eligibility** 25)

**Triggers:** every eligibility row in {NON_COMPLIANT, NEEDS_REVIEW, CONFLICTING, UNVERIFIED-because-ambiguous}, plus detected cross-clause conflicts (`verify.critic`), JV silence, BOQ findings with severity ≥ medium, and spec references missing.

**Row schema (`prebid_queries`):**

| Column | Content |
|---|---|
| `sl_no` | 1..n |
| `document` | NIT / ITB / GCC / SCC / Specs / BOQ (from the section map) |
| `clause_ref` | Exact clause number from the section map (not the LLM's free text) |
| `page` | Verified page |
| `existing_provision` | Verbatim quote (verified) |
| `query` | Neutral, specific question ("Please confirm whether works completed under a JV in which the bidder held 60% share will be counted at 60% of their value.") |
| `requested_modification` | Optional and specific ("Kindly relax similar work from 1×80% to 1×60%, consistent with the Manual for Procurement of Works 2025 §3.9.1(b) which allows 3×40/2×50/1×80.") |
| `justification` | Rule-based where possible (GFR/Manual citation from a whitelist), never invented law |
| `source` | `eligibility_gap` / `conflict` / `boq_finding` / `jv_silence` / `user_added` |

**LLM role:** draft `query` and `requested_modification` only. Quotes, clause and page come from verified data. Justifications may cite only entries in a curated rule whitelist (GFR 2017 rules 153, 161, 170, 171, 173; Works Manual 2025 §3.9.1, §5.1.1-5.1.3; Goods Manual 2024 ch.1 para 4-5; PPP-MII Order 19.07.2024). A post-check rejects any citation outside the whitelist.

**Outputs:**
- **DOCX:** the department's usual pre-bid format: table with letterhead, reference, date, signatory (`src/screens/company/Letterhead.jsx` data).
- **CSV** for CPPP/GePNIC "Pre-bid query" upload.
- **Email body** (mailto with subject "Pre-bid queries — {ref} — {company}").
- The pre-bid meeting date and the query deadline come from extraction and create a reminder.

### 4.6 Submission Packet Builder: Bid Pack v2 (S4, migration `0012_prebid_bidpack`, stages `bidpack.narrative`, `bidpack.review`; included in **bid file** 60)

**Step 1: annexure checklist mapped to the NIT** (`extract.submission`). The output is `bid_pack_items` rows, each with:
- `{item, nit_form_ref ("Annexure-IV", "Form T-3"), cover (1|2|both), format_source (page range of the blank form), signer (authorised signatory|CA|notary|bank), stamp_paper_value_inr, notarised bool, source (vault doc type|generated|user_upload), status (ready|needs_fill|missing|expired), page}`.

**Step 2: generate each fillable form in the NIT's own wording.** Render the blank form text from its verified pages, then fill fields from the vault. Every unfilled field is `[[FILL: field name]]`, so the pack can report "N fields to fill before you sign". Standard set:
- Cover letter / bid submission letter (NIT format if given, else a CPWD-style default flagged "default format")
- Undertakings: no-blacklisting, no-relative, integrity pact pointer, non-tampering of BOQ, acceptance of all terms incl. corrigenda (lists the corrigendum numbers and dates)
- Affidavits (stamp-paper value from the NIT)
- Technical compliance matrix: requirement × "Complied / Not complied / Deviation" × proof document × page in our pack
- Experience table (similar works) in the NIT's column order, with updated values (simple 7%/yr) shown separately
- Bid capacity computation sheet (A, M, N, B with sources)
- Financial capacity (turnover table with CA-certificate references)
- Key personnel and machinery declarations (only when the NIT asks; placeholders, never invented names)
- EMD/BSD instrument sheet (amount, validity ≥ bid validity + 45 days, beneficiary from the NIT)
- Methodology/work programme, **only when the NIT asks for one**, grounded on `scope` + BOQ top items + specs (`bidpack.narrative`). No forced IS/IRC citations: codes may be cited only if they appear in the NIT/specs text (verified).

**Step 3: Cover split.** Cover-1 = technical/PQ; Cover-2 = BOQ/price. The leak scanner runs **only on Cover-1 narrative sections**, with an allow-list of numeric patterns: experience values, turnover, stamp paper, EMD and fee amounts. It flags percentage discounts, "our rate", "quoted amount", and the BOQ total.

**Step 4: final check (`bidpack.review`, structured JSON):** per item `{check, status pass|fail|warn, evidence_page, fix}`. Checks:
- All corrigenda acknowledged by number
- Validity dates (documents ≥ closing, BG ≥ bid validity + 45)
- Signatory consistency
- No `[[FILL]]` left in "ready" items
- Cover leak
- Preferences consistent with R1-R8
- Stamp-paper values
- Page count of uploads within portal limits [U: per portal]

Results are persisted (today lost on navigation, `src/data/hooks.js:155-157`).

**Delivery:** a ZIP with folders `Cover-1/` and `Cover-2/`, each file named `NN_<form-ref>_<short-name>.docx/.pdf`, plus `00_Checklist.pdf` listing every item with status, cover, signer and page.

### 4.7 Go/No-Go Decision Brief (S4, `GET /api/tenders/{id}/brief`)

PLAN-2 Task B6 computes a single object on the server. Its JSON contract is shared with PLAN-3 Task B1. It drives the sticky decision bar and the brief card. Fields:

- **Stage state.** `stage_state`: whether read, eligibility and bid file are paid, locked, or `free_today`.
- **Verdict.** `verdict` (`ELIGIBLE` / `LIKELY_ELIGIBLE` / `NOT_ELIGIBLE` / `NEEDS_REVIEW`, plus a score). It is `null` until eligibility is paid. `blockers` lists the top 3, each with a citation and a fix link; it is empty until eligibility is paid.
- **Dates.** `closing_at`, `prebid_meeting_at`, `prebid_query_deadline`.
- **Money.**
  - `value_inr`, `emd_inr` and `tender_fee_inr`.
  - `emd_exemption` with a status (`granted` / `denied` / `not_stated` / `not_applicable`) and the NIT citation, computed by the preference engine.
  - `performance_security_pct`.
- **Capacity.** `bid_capacity_inr` and `headroom_inr`.
- **Rules found.** `rules_found` gives the total and counts by category. It is always shown; before eligibility is paid it serves as the teaser.
- **Context.** `risks` and `corrigenda` (field, was, now, citation).
- **Next action.** `next_action` (`read` / `eligibility` / `fix_blockers` / `bid_file` / `submit`) with `cost_credits`. On `NOT_ELIGIBLE` it is `fix_blockers`, never `bid_file`.
- **Readiness.** `readiness` (`profile_pct`, `missing[]`), computed by `profile_readiness()`. The same function drives the first-eligibility gate and the Brevo setup drip.

Before eligibility is paid, the user sees counts and readiness gaps but no verdict. The paywall rule stays intact.

### 4.8 Team and consultant workflows (S7, migration `0016_team_workspaces`)

- **Model:**
  - `memberships(user_id, tenant_id, role: owner|admin|bidder|viewer)`
  - `client_companies` under a consultant tenant: each has its own vault, letterhead, tenders and instruments
  - Credits pooled at the consultant tenant
- **Switcher in the top bar:** "Acme Builders ▾". Every query is scoped by `company_id`; there is a cross-client "All clients" deadline board.
- **Bulk triage:** pick a tender, then "Check against all my clients". This runs eligibility per client; each check is a separate paid eligibility stage (25 each, re-runs free). The output is a matrix of clients × verdict.
- **Audit:** every action logs `actor_user_id`, so the consultant can show a client who did what.
- **Roles:** viewer sees results but cannot spend; bidder can spend up to a per-month credit limit set by the owner.

---

## 5. Product clarity and credits validation

### 5.1 Does 15 / 25 / 60 / 1 match perceived value?

| Stage | Credits | What the user believes they buy | What they get today | Perceived value | Verdict on weight |
|---|---|---|---|---|---|
| Read | 15 (1/day free) | "Understand this tender" | Facts + scope + risks from ≤20 pages; requirements **hidden** on Overview (`OverviewTab.jsx:43-121`) | Low: feels like a summary they could get for ₹49 (TenderIQ) or free (TendifyAI) | Weight OK; value must rise (full-pack read, requirement list visible, BOQ findings, `UNPAID_PREVIEW` brief) |
| Eligibility | 25 | "Can I bid?" | Verdict over 2-4 truncated requirements with wrong rules (r-ai.md §3) | **Highest perceived value, lowest delivered accuracy.** One wrong NOT_ELIGIBLE kills trust permanently. | Weight right; add pre-bid queries + preference engine inside it |
| Bid file | 60 | "Ready to submit" | Generic DOCX + a final check that fails every complete file | Medium-low today; highest possible (replaces ₹1,500-5,000 of consultant work) | Weight right once Bid Pack v2 ships; too high today |
| Question | 1 | "Quick answer" | Vector-only answer, no streaming | Low; **per-question charge creates anxiety** (suggestion chips spend a credit on one tap, `src/screens/tender/AskTab.jsx:69`) | Change: first 20 per paid tender free |

### 5.2 Where credit anxiety appears (from r-frontend.md)

1. **One-click 25/60-credit spends from list rows with no confirm:** `src/screens/Today.jsx:150`, `src/screens/Tenders.jsx:135-137,174`.
2. **"cr" means credits next to "₹1.84 Cr":** `src/ui/index.jsx:50`, `src/lib/costState.js:17-28`. Ambiguous money units in a money product.
3. **The first eligibility check runs on an empty profile.** Trial users go straight to the tender (`src/screens/public/SignIn.jsx:105`), so the 25 credits buy "Paper missing".
4. **Paywall with no teaser:** three generic bullets (`src/screens/tender/Paywall.jsx:19`); does not say re-checks are free.
5. **A 402 is a dead end:** the dialog goes to `/billing` without `next` (`src/app/AppShell.jsx:324`).
6. **Free credits are invisible:** 25 signup credits (`backend/app/core/config.py:127`) are mentioned on no public page.
7. **Bid file offered after NOT_ELIGIBLE:** `src/data/tender.js:72-74`.
8. **Silent double charge on Ask:** `question` has no idempotency key (`backend/app/services/credits.py`, r-billing-admin §1 race 5).

### 5.3 The "worth 10x what I paid" artifact per stage

| Stage | Price (pricing v2, mid pack ex-GST ₹1.69/credit) | Artifact that must exist | Benchmark it replaces |
|---|---|---|---|
| Read (15 ≈ ₹25) | One-page **Tender Card PDF**: key dates incl. corrigenda, EMD/fee/BSD, PQ list with pages (no verdicts), BOQ size + findings count, top 5 risks with clauses, "documents to collect" list | 1-3 h of reading (₹500-1,500 of an engineer's time) |
| Eligibility (25 ≈ ₹42) | **Go/No-Go Brief + clause-cited eligibility matrix PDF + pre-bid query DOCX/CSV + preference result** (EMD/fee/price-match/MII) | Consultant eligibility opinion ₹1,000-3,000 |
| Bid file (60 ≈ ₹101) | **Submission ZIP**: Cover-1/Cover-2, every annexure in NIT format, fields-to-fill count, compliance matrix, experience + bid capacity sheets, final check report | Consultant bid prep ₹1,500-5,000 per bid (A5) |
| Questions (20 free, then 1) | Streaming answer with verified page chips | — |

### 5.4 Unit economics and pricing v2 (numbers shared with 02 and MASTER)

**AI cost per tender, Profile B (PRODUCTION_BALANCED), 120-page NIT, ₹95/USD, no cross-tenant cache** (derivation in 02):

| Stage | AI cost |
|---|---|
| Read | ≈ ₹20 (triage ₹1.5, selective OCR 10 pages ₹2.4, 3 Flash-Lite specialists ₹3.9, qualification Hydrogen ₹8.6, critic ₹2.9, embeddings ₹1.9) |
| Eligibility | ≈ ₹5 (compliance reasoning ₹3.8 + pre-bid ₹1) |
| Bid file | ≈ ₹21 (narrative ₹13.9 + review ₹7.1); MAX_QUALITY ≈ ₹42 |
| Question | ≈ ₹0.1-0.2 |
| **Full tender (3 stages + 10 Qs)** | **≈ ₹48**; worst case with 3 eligibility + 2 bid-file free re-runs ≈ ₹105 |
| Read on a cross-tenant cache hit (same public NIT already read) | ≈ ₹2 |

**Current packs** (`backend/app/api/plans.py:54-112,429-441`):

| Pack (GST-incl.) | Credits | Ex-GST ₹/credit | Full tender (100 credits) revenue ex-GST | AI cost | Gross margin | With worst-case re-runs (₹105) |
|---|---|---|---|---|---|---|
| ₹199 | 100 | ₹1.686 | ₹169 | ₹48 | **72%** | 38% |
| ₹499 | 500 | ₹0.846 | ₹85 | ₹48 | **44%** | −24% |
| ₹999 | 1,500 | ₹0.564 | ₹56 | ₹48 | **14%** | **−87%** |

Gross margin = (revenue ex-GST − AI cost) / revenue ex-GST. Razorpay fees (~2%) and Render/DB costs are excluded.

**Pricing v2 recommendation (keep the 15/25/60 weights and every trust rule):**

| Pack (GST-incl.) | Credits | ≈ Full tenders | Ex-GST ₹/credit | Full tender revenue ex-GST | GM at ₹48 | GM at ₹105 worst case |
|---|---|---|---|---|---|---|
| Single Tender ₹249 | 100 | 1 | ₹2.11 | ₹211 | 77% | 50% |
| Bidder ₹1,199 | 600 | 6 | ₹1.69 | ₹169 | 72% | 38% |
| Active ₹2,999 | 1,800 | 18 | ₹1.41 | ₹141 | 66% | 26% |
| Consultant ₹6,999 (multi-company) | 5,000 | 50 | ₹1.19 | ₹119 | **60%** | 12% |

At a 30% cross-tenant cache-hit rate on reads, the blended AI cost per full tender drops to about ₹43. Mid packs then land at 70-80% GM.

**Why the price can rise:**
- A full tender at ₹119-211 is still 7-40× cheaper than a consultant (₹1,500-5,000 per bid).
- It sits between BidAssist's ₹299/tender document fee and TenderFlow's ₹599 single pass.
- The ₹49 TenderIQ anchor buys a summary, not a verdict plus a submission pack.
- **Do not compete at ₹49.** Make the Read stage visibly better than any ₹49 summary (full pack, BOQ findings, citations), and keep the free daily read as the ₹0 answer to TenderIQ.

**Other changes:**
- **Questions:** the first 20 per paid tender are free (`pricing.question_free_per_tender` = 20), then 1 credit. Max cost ≈ ₹4. This removes the most frequent micro-decision.
- **Credit validity: 12 months, enforced** by a nightly job. Today "90-day validity" is promised but never enforced (`plans.py:144,460`), and `PaymentOrder.validity_days` defaults to 365 (`backend/app/models/models.py:699`): untrue both ways.
- **Signup bonus (25):** grant only after email verification. Today it is granted before verification (`backend/app/api/auth.py:160-191`), which lets throwaway accounts farm credits. Say it on Landing/Pricing/SignIn: "Free account = 1 eligibility check + 1 free read a day".
- **Kill the copy promising unbuilt features** in pack descriptions ("Multi-User Team Workspaces", "Dedicated Account Manager", "Unlimited Pre-Bid Query Auto-Drafting", `plans.py:84-110`).
- **Show ₹ per tender** on every pack card (`src/screens/public/Pricing.jsx:45-57`, `src/screens/Billing.jsx:108-160`).

### 5.5 Stress test of every business rule

| Rule (ROADMAP_STATUS.md:9-16) | Stress case | Exposure | Guard (owner plan) |
|---|---|---|---|
| Pay per stage 15/25/60/1 | Stage price drifts between code, DB settings and UI (three sources: `credits.py:31-38`, admin settings never read, `src/data/tender.js:14`) | Users see one price and are charged another | Single source `pricing.stage_costs` in runtime_config (PLAN-5) |
| Each stage paid once; re-runs free | A user re-runs the bid file 20× ("free, unlimited Tier-3 calls", r-ai.md finding 9) | 20 × ₹21 = ₹420 on a ₹101 sale | Free re-runs stay, but are rate-limited: eligibility 10/day/tender, bid file 3/day/tender; re-run reuses cached sections, so only changed inputs are re-generated (PLAN-1 cache by input hash) |
| First read each IST day free | 1 free read/day × 30 days × N free tenants | ₹20 × 30 = **₹600/month per active free tenant** at Profile B with no cache | Require a verified email; cross-tenant SHA cache (≈₹2 on a hit); `ai.budget.daily_inr_global` kill switch, with free reads degrading to "queued, ready by 9 am" when over budget; per-IP/device signup throttle |
| Company setup free, ≤30 docs/day | 30 docs × ~2.6k in + 1.5k out ≈ ₹1-2/day/tenant on Flash-Lite. Slot spent even on failure (`credits.py:416-450`) | Low cost; slight unfairness | Release the slot on a system failure; keep the cap |
| Paid results never shown before payment | Concurrent same-stage requests: A fails and refunds, B still returns results (r-billing-admin §1 race 1) | Free verdict leak + double LLM cost | Per-tender stage advisory lock (PLAN-2 Task B0) |
| Failed stage never charged; auto refund | Process killed mid-eligibility after commit (`compliance.py:658-667`): no refund ever. Eligibility "succeeds" on a tender with 0 requirements (`:652-656`) | Charged for nothing; support tickets | Move eligibility and bid file onto the job queue with `on_failure` refund; refuse to charge unless the tender is `ready` and `requirements ≥ 1` (402 → 409 `tender_not_ready`) (Task B0) |
| Discovery pre-qualification free | ITR at ₹0.50/call for feed + digest + watch | ~₹9,500/mo at a daily summary sync (A6) | Budget in `corrigendum_watch.max_calls_per_day`; cache ITR responses 6 h |
| Final check included in bid file | Every `/audit` call is an LLM call (`generation.py:272-337`) | Small (≈₹7 each) | Cache by bid-pack content hash; 10/day/tender |
| Extra files attached to a tender read free with no cap (`tenders.py:258-281`) | Attach 50 PDFs to one paid tender | Uncapped AI cost | Max 15 documents and 600 pages per tender for the read; beyond that ask for a second read (15) |

---

## 6. Summary of actions owned by PLAN-2

| # | Action | Sprint | Migration |
|---|---|---|---|
| A0 | Delete the 6 theater services, their routes and flag | S3 | — |
| A1-A5 | Corrigendum watch, content detection, diff, apply-with-replacement, impact + alert | S3 | `0010_corrigendum_watch` |
| A6-A8 | BOQ parser v2, SoQ-in-PDF, abnormality rules + export | S3 | `0011_boq_analysis` |
| B0 | Stage lock, not-ready guard, job-queue eligibility/bid file with refund | S4 | — |
| B1-B2 | Company profile v2 + preference engine (R1-R8), one MSE rule | S4 | `0013_company_profile_v2` |
| B3 | JV math from extracted rules | S4 | (in 0013) |
| B4 | Pre-bid generator + DOCX/CSV | S4 | `0012_prebid_bidpack` |
| B5 | Bid Pack v2 (checklist, NIT-format forms, Cover split, scoped leak scanner, structured final check, ZIP) | S4 | (in 0012) |
| B6 | Go/No-Go brief endpoint + `profile_readiness()` | S4 | — |
| B8 | First 20 questions per paid tender free (idempotent counter) | S4 | — |
| B7 | Profile-readiness gate before the first eligibility | S4 | — |
| C1-C3 | Memberships, client companies, switcher, bulk triage | S7 | `0016_team_workspaces` |
| C4 | Free discovery shortlist (`POST /api/discovery/{irn}/shortlist`, `bid_stage='shortlisted'`) | S7 | (in 0016) |

Pricing v2 packs, the questions-free allowance, credit expiry and the verified-email bonus are implemented in PLAN-5 Phase E (`0015_pricing_v2`) and PLAN-5 Phase B (runtime_config keys).
