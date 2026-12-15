# BidBharo — Market-Readiness Audit v2: Executive Scorecard

**Date:** 2026-12-15 · **Branch:** `ui-ux-rework` (HEAD `e24c70e` + uncommitted working tree) · **Method:** full read of `backend/app/` and `src/` by five parallel audits (AI pipeline, billing/admin/infra, email/lifecycle, frontend, market + vendor pricing), key citations spot-checked by hand, scratch production build, vendor pricing pages and official DoE/DPIIT PDFs read on 2026-12-15. FX: ₹92.2/USD (budgeted at ₹95).

This is v2 of `docs/audit-2026-12/`. Since v1 (same day, morning), Phase 1 landed: server-side metering, refunds, paywall, security P0s, durable job queue, Alembic baseline, frontend rebuild. v2 judges the product a paying Indian tender manager would meet **today**, not the code's intentions.

| Doc | What |
|---|---|
| [01-MARKET-AND-PRODUCT-AUDIT.md](01-MARKET-AND-PRODUCT-AUDIT.md) | ICPs, competitors, feature depth, credits validation, pricing v2 |
| [02-AI-PIPELINE-AND-MODEL-ARCHITECTURE.md](02-AI-PIPELINE-AND-MODEL-ARCHITECTURE.md) | Pipeline teardown, agentic redesign, model routing matrix, unit economics |
| [03-UI-UX-AND-PRODUCT-REPRESENTATION-AUDIT.md](03-UI-UX-AND-PRODUCT-REPRESENTATION-AUDIT.md) | Workbench / Go-No-Go / pipeline verdict, page-by-page audit, design system v2 |
| [04-BREVO-EMAIL-AND-LIFECYCLE-ARCHITECTURE.md](04-BREVO-EMAIL-AND-LIFECYCLE-ARCHITECTURE.md) | Email audit, deliverability, CRM sync, webhooks, lifecycle catalog |
| [05-ADMIN-CONTROL-PLANE-AUDIT.md](05-ADMIN-CONTROL-PLANE-AUDIT.md) | Admin audit (incl. ledger clamp bug), Deep Admin Control Center design |
| [plans/](plans/) | PLAN-1 … PLAN-5 + MASTER-EXECUTION-ROADMAP |

---

## 1. Overall market-readiness score: **4.1 / 10**

A contractor who uploads a real 150-page CPWD/PWD pack today gets a polished UI wrapped around an AI that read **at most 20 of the pages**, kept **2–4 requirements** before its output was silently cut off, and then ran eligibility rules that are only right for some authorities. The trust machinery (server-side charging, refunds, verified citations, honest "Not found") is genuinely good. The thing being charged for is not yet good enough to buy twice.

| Dimension | Score | Weight | Why (evidence) |
|---|---|---|---|
| **Product Value** | **4** | 25% | Right primitives (read → eligibility → bid file; clause-cited rows; EMD ledger; win/loss) and the best screen (Eligibility, 8/10) is genuinely useful. But the verdict rests on a 20-page sieve (`backend/app/services/ingestion.py:372-376`) and a 2,048-token output cap (`backend/app/services/llm_router.py:689-690`), the bid file is generic, the final check flags every complete bid as a price leak (`backend/app/services/bid_compiler.py:658-665`), no corrigendum monitoring, no real BOQ analysis, no Go/No-Go surface. |
| **AI Quality & Depth** | **3** | 20% | Ingestion 4, extraction 4, eligibility 3, Q&A 4, bid file 3, final check 2, router 5, cost control 4 (02 §1). Single-pass extraction, no schema validation, invented defaults (120-day validity, 12-month DLP at `ingestion.py:720-721`), unit double-scaling (`backend/app/api/compliance.py:318-319`), vector-only "hybrid" RAG with a 280-chunk cap (`ingestion.py:935-937`), production default model `llama-3.3-70b-versatile` left Groq self-serve on 2026-08-16. |
| **UI/UX & Aesthetics** | **6** | 15% | Rebuilt app is calm, token-based, code-split, honest (6.5/10 app; Admin 4/10). Funnel leaks at every hand-off: invisible welcome credits, paid check on an empty profile, read hides the criteria, 402 dead end (`src/app/AppShell.jsx:324`). Tender page is a 7-tab document with a modal PDF, not a verification workbench. P1 bugs: Add-tender focus trap (`src/app/AppShell.jsx:210-213` + `src/ui/index.jsx:251-282`), TenderPage CSS split (`src/screens/screens.css:3`). |
| **Speed & Architecture** | **5** | 10% | Good: route code-splitting (90 KB gz entry), Postgres job queue with SKIP LOCKED + refunds (6.5/10). Bad: bid file runs 3 sequential LLM calls inside the HTTP request (`backend/app/api/generation.py:153-200`), no streaming (SSE client unused, `src/services/api.js:563-600`), Render free plan sleeps (scheduler runs late or never), no per-job timeout, observability 2.5/10. |
| **Credits & Unit Economics** | **5** | 15% | Metering engine is solid (7/10: atomic conditional debit, idempotent stage keys, refund-once in `backend/app/services/credits.py:128-242`). Payments 4/10 (webhook swallows errors, `backend/app/api/plans.py:1053-1056`; fabricated "PAID" invoices for unknown numbers, `plans.py:881-890`). Ledger 4/10 (admin clamp). Pricing is **too cheap to survive the upgrade**: the ₹999/1,500-credit pack earns ₹56 ex-GST per full tender against ~₹48 of AI cost for the redesigned pipeline. |
| **Brevo Email & Lifecycle** | **2** | 10% | Prod OTP/reset blocked by Brevo IP allow-listing; single synchronous attempt, no retry; empty key reports success; old `noreply@bidkaro.com` sender; 7 templates link to `localhost:5173`; no unsubscribe, List-Unsubscribe, webhook or suppression; digest silently off for default signups because one bundled consent box gates it (`backend/app/services/alerts.py:187-188`). |
| **Admin Control Plane** | **3** | 5% | Real tenant/credit/pack CRUD, but Economics/Governance settings are placebo (`system_settings` never read), Overview shows hard-coded "Llama 3.3 70B" and "85%+ margin" (`src/components/admin/AdminOverviewTab.jsx:188,210`), dossier reads wrong field names, credit deduction clamps balance but not ledger (`backend/app/api/admin.py:394`), no jobs/payments/refunds views, zero tests. |

Weighted: 0.25·4 + 0.20·3 + 0.15·6 + 0.10·5 + 0.15·5 + 0.10·2 + 0.05·3 = **4.1**. Target after the MASTER roadmap (~14.5 weeks): **8.5**.

---

## 2. The brutal truth: why a real tender manager tries the free daily read and still does NOT buy credits

1. **The read misses the clauses that decide the bid.** Only 3 forced + 17 keyword-scored pages reach the model (`ingestion.py:372-376`). The sieve matches substrings without word boundaries (`pan`⊂company, `nit`⊂unit; `backend/app/services/lexical_sieve.py:148-149`) and has no keywords for JV, bid capacity or enlistment. On a 150-page pack, ITB/PQ pages lose to GCC and form pages. The manager sees a confident summary that omits the turnover and similar-work criteria they already know are in there. One such miss and they stop trusting it.
2. **The requirement list is silently truncated.** Groq caps every completion at 2,048 tokens; extraction asks for 6,144 and puts `raw_requirements` last in the schema. Brace-repair then hides the cut (`ingestion.py:676-684,736,762`). Eligibility runs on 2–4 requirements and still says "complete".
3. **The verdict can be wrong in both directions, and confidently.** Unit double-scaling turns "₹1.35 Crore" into ₹1.35×10¹⁴ and blocks a qualified bidder (`compliance.py:318-319`); "Com**pan**y registration" passes on GST+PAN (`compliance.py:494`); similar work ignores the NIT's own threshold and 7-year window and uses 10% compound escalation (`backend/app/services/procurement_math.py:65-149`) — a ₹3 Cr work from 2010 qualifies for a ₹10 Cr tender. The MSE EMD rule says "exempt" in the matrix and "not allowed on works" in the final check. A contractor who follows the matrix and skips EMD on a works tender is rejected at bid opening.
4. **The 60-credit bid file is generic and its own final check fails it.** Methodology/QC prompts get only title, ref, authority, period and value (`bid_compiler.py:366-370`), are told to cite IS/IRC/MoRTH codes (hallucination magnet), default to highway QC for a dispensary building. Then the final check flags the bidder's own experience table and the stamp-paper line as a CRITICAL "commercial leak", so `is_submission_ready` is effectively always false.
5. **Nothing watches the tender after the read.** Corrigenda are detected by filename (`backend/app/api/tenders.py:121-122`): "Corri-1.pdf" is re-read as a new NIT and overwrites facts. Applying a corrigendum deletes the old requirement without inserting the new one. Imported tenders are never polled for `last_changed`. Closing-date extensions never reach `tenders.closing_at`. Missing a corrigendum is the single most expensive failure in Indian bidding; incumbents alert on it.
6. **The free hook is invisible and the promise is wrong.** Signup grants 25 credits (one eligibility check) and no public page says so; "Check a tender free" only reads. Trial users land on the tender with an empty company profile, so their first 25 credits buy a page of "Paper missing" (`src/screens/public/SignIn.jsx:105`, `src/screens/tender/Paywall.jsx`).
7. **Paying is a dead end.** A 402 sends the user to `/billing` with no `next` and nothing resumes after payment (`src/app/AppShell.jsx:324`). Razorpay webhook secret is unset in prod and the webhook returns 200 on any exception, so a closed tab after paying can mean paid-but-uncredited until a manual grant.
8. **Email — the channel Indian contractors actually act on — is broken.** OTP sign-in and password reset return 500 in prod today; the daily digest is off for most new users; no closing-in-48h, corrigendum, EMD-expiry or low-credit emails fire; sender is the old brand. No WhatsApp.
9. **Cheap AI tools already anchor the price and the incumbents own discovery.** TenderIQ sells "Can I bid?" for ₹49 + GST per tender; BidAssist ₹299/tender with WhatsApp alerts; Tender247 now markets AI eligibility (tender247.ai). BidBharo's discovery depends on a 2.5-week-old third-party API (ITR) without a written licence. A buyer comparing on features sees parity; the only defensible edge — indisputable, clause-cited verdicts on full 80–250-page packs plus a submission-ready pack — is exactly what is not yet delivered.
10. **Long jobs look frozen and the proof is awkward to check.** Eligibility, bid file and Ask show only spinners; the read shows regex-guessed steps from a 4 s poll. The PDF opens as a modal raster page, one at a time, covering the checklist. Verifying 30 clauses means 30 open-read-close cycles. Managers who cannot verify quickly do not trust; managers who do not trust do not pay.

---

## 3. Top 15 highest-ROI upgrades

Score = (Willingness-to-Pay impact 1–5 × Retention impact 1–5) ÷ Effort (S=1, M=2, L=3, XL=4).

| # | Upgrade | WTP | Ret. | Effort | Score | Plan / Sprint |
|---|---|---|---|---|---|---|
| 1 | **Kill the silent truncation**: detect `finish_reason=="length"`, extract requirements in their own call, Pydantic-validate, fail+refund instead of shipping partial output | 5 | 4 | S | **20** | PLAN-1 A / S0 |
| 2 | **Correct eligibility math**: thresholds from the NIT, 7-year window, 7% simple escalation, category routing (not title substrings), rupee-only numbers, unified MSE rule (micro+small; works per NIT), ignore unverified facts/citations | 5 | 4 | S | **20** | PLAN-1 A / S0 |
| 3 | **Funnel repair**: show welcome credits, profile-readiness gate (3 numbers inline) before the first eligibility, list criteria after the paid read with a teaser count, 402 → inline pack picker → resume action | 5 | 4 | S | **20** | PLAN-3 A + PLAN-2 B / S0–S1 |
| 4 | **Fix production email**: Brevo IP, `bidbharo.com` authenticated sender, startup guard on empty key, html.escape, localhost links, decouple digest from marketing consent | 3 | 5 | S | **15** | PLAN-4 A / S0 |
| 5 | **Final-check false positives**: scope leak scanner to narrative sections, real `tender_category`/`is_msme`, structured findings saved to DB | 4 | 3 | S | **12** | PLAN-1 A / S0 |
| 6 | **Full-document pipeline**: triage + section map + selective OCR + 4 parallel specialist extractors + deterministic verification (value-in-snippet) — removes the 20-page blind spot | 5 | 5 | L | **8.3** | PLAN-1 C / S2 |
| 7 | **Corrigendum watch & impact alerts**: content-based detection, ITR `last_changed` poll, field-level diff, closing date/EMD history, in-app + email alert | 5 | 5 | L | **8.3** | PLAN-2 A / S3 |
| 8 | **Go/No-Go Decision Brief + sticky decision bar** (verdict, days left, cash locked, top blockers, next action) | 5 | 3 | M | **7.5** | PLAN-2 B + PLAN-3 B / S4 |
| 9 | **Cost ledger + runtime model router** (`llm_calls`, `runtime_config`, profiles TESTING_FREE / PRODUCTION_BALANCED / PRODUCTION_MAX_QUALITY) | 2 | 3 | S | **6** (enables everything else) | PLAN-1 B + PLAN-5 B / S1 |
| 10 | **Pre-bid query generator** (clause-cited table, DOCX/CSV, inside eligibility) | 4 | 3 | M | **6** | PLAN-2 B / S4 |
| 11 | **Ledger + payment integrity**: admin clamp + row lock, CHECK ≥ 0, nightly reconciliation, webhook 5xx on failure, reconciliation of `created` orders, GST-correct sequential invoices | 3 | 4 | M | **6** | PLAN-5 A,E / S0,S7 |
| 12 | **Split-pane Tender Workbench** (pdf.js text layer left, clause-cited items right, list↔page sync, next-unverified jump) | 4 | 4 | L | **5.3** | PLAN-3 B / S6 |
| 13 | **BOQ analyzer v2** (GePNIC multi-row headers, SoQ-in-PDF, freak-rate/unit-mismatch/subtotal/outlier flags) | 4 | 4 | L | **5.3** | PLAN-2 A / S3 |
| 14 | **Bid Pack v2 + self-critique reviewer** (annexure checklist mapped to NIT formats, Cover-1/Cover-2 split, fields-to-fill count, ZIP) | 5 | 3 | L | **5** | PLAN-1 D + PLAN-2 B / S4 |
| 15 | **Pricing v2** (₹249/100 · ₹1,199/600 · ₹2,999/1,800 · ₹6,999/5,000; first 20 questions per paid tender free; 12-month validity enforced) | 3 | 3 | S | **9** but **must follow #6–#8** — price up only after value is up | PLAN-5 E / S7 |

Order matters more than the score: #15 is cheap but raising prices before #1–#8 ship converts badly.

---

## 4. Recommended end-to-end execution order

Full detail, gates and migration numbering in [plans/MASTER-EXECUTION-ROADMAP.md](plans/MASTER-EXECUTION-ROADMAP.md).

| Sprint | Weeks | Theme | Exit gate (summary) |
|---|---|---|---|
| **S0** | 1 | Stop the bleed: ops week-0, `0005_ledger_integrity`, AI hotfixes #1/#2/#5, email hotfixes #4, frontend P1 bugs, legacy `/plans/consume` removed, demo-checkout guard | OTP delivered in prod; 10-pack smoke shows ≥15 requirements per NIT; `SUM(ledger) == balance` for all tenants |
| **S1** | 1 | Spine: `0006_llm_calls`, `0007_runtime_config_admin_audit`, router profiles, Sentry, eval harness (10 gold packs), Admin AI console v0 + unit economics v0 + jobs monitor v0, design tokens v2 | Every LLM call has a cost row; switching profile in Admin changes the next call's model without redeploy |
| **S2** | 2 | Full-document pipeline: `0008_document_index`, `0009_extraction_runs`, triage, selective OCR, specialist agents, verification, FTS, SSE steps | Eval (30 packs): field recall ≥0.90, verified-citation rate ≥0.85, p50 read ≤90 s for 120 pages |
| **S3** | 2 | Corrigendum watch + BOQ analyzer: `0010`, `0011` | Corrigendum on a gold pack updates closing date + requirement; BOQ parse ≥95% rows on 10 GePNIC sheets |
| **S4** | 2 | Decision + submission: Go/No-Go brief, MSE/Startup/MII/JV engine, pre-bid generator, Bid Pack v2 + reviewer, readiness gate: `0012`, `0013` | Final check passes a complete gold bid with 0 false CRITICALs |
| **S5** | 1.5 | Brevo lifecycle: `0014_email_lifecycle`, webhook, suppression, consent ledger, sync, 14 flows, preference center | DMARC aligned; sandbox suite green; bounce → suppression in <1 min |
| **S6** | 2 | Workbench UI + streaming; Admin RBAC + step-up + support ops | Playwright visual smoke green; verify-30-clauses task ≤6 min in usability test |
| **S7** | 2 | Pricing v2 + pipeline board (DnD + calendar + .ics) + team/consultant: `0015`, `0016` | GM ≥60% on the cheapest pack per unit-economics dashboard |

---

## 5. Recommended first move

**Execute S0 now, starting with PLAN-1 Phase A tasks 1–3 (truncation + validation + eligibility math) in parallel with PLAN-5 Phase A (ledger integrity) and the PLAN-4 Phase A email hotfixes.** These are small (each ≤1 day), need no new architecture, and change what a paying user sees on their very next tender. Everything larger (S2 pipeline, S4 brief, S6 workbench) depends on S1's cost ledger and runtime config, so do not start them before S1 lands.
