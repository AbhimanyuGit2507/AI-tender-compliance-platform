# BidBharo — Full Product, Engineering, Production & Market Audit

**Date:** 2026-12-15 · **Scope:** HEAD `e24c70e` + uncommitted work in this audit · **Method:** full read of `backend/` and `src/`, test + lint + build runs, live production probes (Render API, Render logs 2026-12-11 → 12-12, Vercel API, public endpoints), competitor research (30+ vendors), India Tenders Register API spec review.

Appendices (full detail, every finding with `file:line`):

| # | File | What |
|---|---|---|
| A1 | [A1-backend-audit.md](A1-backend-audit.md) | Backend audit: pipeline, security, reliability, LLM, data model, P0/P1/P2 list |
| A2 | [A2-backend-services-deep-dive.md](A2-backend-services-deep-dive.md) | Every service in `app/services/` + workers |
| A3 | [A3-backend-api-deep-dive.md](A3-backend-api-deep-dive.md) | Every router in `app/api/` |
| A4 | [A4-frontend-ux-audit.md](A4-frontend-ux-audit.md) | Route map, journey trace, every page/modal rated, architecture, a11y, SEO, redesign |
| A5 | [A5-competition-and-market.md](A5-competition-and-market.md) | 30+ competitors, feature-gap matrix, market sizing, pricing, positioning |
| A6 | [A6-india-tenders-register-api.md](A6-india-tenders-register-api.md) + `itr_openapi.json` | ITR API: auth, endpoints, coverage, pricing, licence, alternatives |

> **Correction to A1 §0.1:** the live Render service *does* set `APP_ENV=production` and a non-default 48-char `APP_SECRET_KEY` (verified by comparing against the committed default without printing it). The JWT-forgery P0 is therefore **not live today**. It remains a footgun: `render.yaml` still declares the wrong names (`ENVIRONMENT`, `SECRET_KEY`), so any fresh deploy from the blueprint *would* boot in dev mode with the committed key. Fix the blueprint and make the secret mandatory in production.
>
> **Note on A4:** A4 lists `TenderDiscovery.jsx` as dead code. It was rewritten and re-routed in this audit (see §8).

---

## 0. Verdict in one paragraph

BidBharo has a good idea aimed at a real, huge market (₹5 lakh crore/yr on GeM alone, MSEs take 47% of value), and the right core primitives (PDF → requirements → deterministic eligibility math → compliance matrix → bid package). But today it is a **demo wearing production clothes**: the live system has an expiring database (4 days), an email provider that blocks every OTP, a retired LLM model, a BOQ parser that crashes on the most common Indian BOQ format, ingestion that reports "success" on zero extracted text, several account-takeover and free-credit holes, billing enforced in the browser, and "AI" features that fabricate confident output when the model fails. Its main AI features (upload-analysis, compliance matrix, bid package, chat) are already table stakes: at least 8 Indian tools sell them, some at ₹999/month. The moat must come from **discovery + alerts + vault-proven eligibility + award/L1 intelligence + Hindi/WhatsApp UX**, none of which exist yet (discovery now started, §8).

**Overall: 3.5 / 10.** Reachable 8.5+/10 in ~12 weeks with the plan in §10.

---

## 1. Scorecard

| Area | Score | Why (short) |
|---|---|---|
| **Business idea** | 8 | Large, under-digitised market; MSE preference policy tailwind; real pain (eligibility, docs, corrigenda, EMD) |
| **Positioning / differentiation (today)** | 3 | Core features are commodity in India; no data moat; generic "AI bidding" copy |
| **Business abstraction / domain model** | 4 | Good nouns (Tender, Requirement, CompanyFact, ComplianceResult, BOQItem, Corrigendum); missing PublicTender, Bid/Pipeline, EMD/BG, Award, Team/Roles; Tender = per-tenant copy with no source identity |
| **Pricing / monetisation design** | 4 | Credits + UPI is right for MSMEs; but charging is client-side, "Cr" = credits collides with ₹ crore, stage names mismatched |
| Backend architecture | 3 | God-files (`company.py` 1437 LOC, `ingestion.py` 1147), two divergent job paths, services import API layer, no migrations |
| Backend security | 2 | `/auth/migrate` tender theft, email-list admin w/o verification, Google token `aud` unchecked, unauth page images + `/storage`, webhook unsigned when secret unset |
| Reliability / ops | 2 | Render free (sleeps, 29 s cold start, ephemeral disk), in-process `create_task` jobs, DB expiring 2026-12-19, no Redis, no error tracking |
| AI / LLM pipeline | 3 | Real cascade + deterministic math is good; silent stubs on failure, no schema validation, 280-chunk truncation, OCR off in prod, corrigendum flow dead |
| RAG quality | 3 | Only vector leg works (FTS column never populated, `clause_ref` NULL); corrigendum chunks hidden as superseded |
| Payments | 5 | Razorpay order/verify/idempotency done right on happy path; metering not server-side |
| Frontend architecture | 3 | 1 MB single bundle, 890-LOC god context, 99-method `api.js`, 2,409 inline style objects, no data-fetching layer |
| Frontend UX / flow | 4 | Two live crashes, first upload dead-end, fake numbers shown as real, jargon, no Hindi |
| Accessibility | 1 | 12 `aria-*` in the app, no focus styles, modals without Esc/focus trap |
| SEO / marketing site | 2 | SPA with no prerender; `/robots.txt` and `/sitemap.xml` return the SPA HTML (verified live) |
| Tests | 3 | Full run in this audit: **86 passed, 5 failed** (`test_company_vault` ×2, `test_e2e_pipeline`, `test_razorpay_endpoints` ×2: all `UndefinedTableError` for `company_documents` / `payment_orders`, because the schema comes from `create_all`, not migrations). Tests share the live dev DB with no isolation; no IDOR/webhook/race tests; 0 frontend tests |
| Observability | 2 | structlog unconfigured, no metrics, no Sentry, LLM cost not persisted per tenant |
| Honesty of output ("feature theater") | 2 | `swarm_review` returns "BID READY 88" on LLM failure; forms pre-fill false declarations; admin metrics invented |

---

## 2. What BidBharo provides (as built)

1. **Public site**: landing, 5-step Solutions, Required Docs, Blog, Contact (form sends nothing), Privacy, Terms.
2. **Guest trial** (`/try`): one anonymous upload/day.
3. **Auth**: email+password, OTP via Brevo, Google SSO.
4. **Onboarding wizard → Company Vault**: GSTIN/PAN/Udyam, turnover, projects, categorized company documents, letterhead studio.
5. **Tender workspace** (per tender): upload NIT/BOQ/corrigendum files → Summary, Eligibility (compliance matrix with page citations), Document proof, BOQ & corrigenda, Bid package compiler (Cover-1 forms, cover letters, DOCX), chat copilot with citations.
6. **Advanced AI**: clause graph, Monte-Carlo probability-to-win, mock evaluation committee, swarm review, voice briefing, drawing detector — mostly theater (A2).
7. **Payments**: credit packs via Razorpay (UPI-first), ledger, GST invoices.
8. **Admin**: metrics, tenants CRM, credits, plans, settings, logs.
9. **Discovery**: was 6 hard-coded fake tenders with fake imports; now a live feed (this audit, §8).

---

## 3. Pipeline — stage-by-stage audit

| # | Stage | Where | What actually happens | Rating | Top defects |
|---|---|---|---|---|---|
| 1 | Upload | `api/tenders.py:34` | Auth optional; anon gets random `tenant_id` with no Tenant row; size checked after full read; ext-only check | 3 | No file-count cap; anon FK failure leaks SQL in 500; zip accepted but unsupported |
| 2 | Dispatch | `tenders.py:148-178` | Celery if Redis, else bare `asyncio.create_task` (prod path) | 2 | No task reference kept (GC-able), no concurrency cap, lost on sleep/redeploy; "recovery" re-runs live jobs from `GET /api/tenders` → duplicates |
| 3 | Hash / cache | `ingestion.py:181` | Global `ParsedArtifact` by sha256 | 4 | Caches regex-fallback/stub output forever |
| 4 | Extract | `ingestion.py:255, 477-521` | PyMuPDF text; DOCX paragraphs only; XLSX via openpyxl | 3 | **`.xls` crashes** (`File is not a zip file`, seen live); DOCX tables dropped |
| 5 | Classify | `document_classifier.py` | Regex, *before* OCR | 2 | Scanned NITs → `invalid_empty`; `"pan" in filename` false positives |
| 6 | OCR | `ingestion.py:525-563` | Multimodal LLM per page | 1 (prod) | Prod has no OpenRouter/Gemini key → OCR never runs; scanned PDF "succeeds" with `chunk_count=0` (seen live) |
| 7 | Extraction | `ingestion.py:609-800` | LLM JSON on raw text ≤128k chars | 3 | No schema validation; regex fallback invents requirements with fake clause refs; `<50,000` treated as crores |
| 8 | Chunk / embed | `ingestion.py:804-880` | 400-word windows, fastembed bge-small | 3 | `MAX_CHUNKS=280` silent truncation; corrigendum chunks stored `is_superseded=True`; model re-downloaded each boot (Docker pre-cache path mismatch, seen live) |
| 9 | RAG / chat | `rag_hybrid.py` | Designed 4-leg RRF + rerank; only vector leg live | 3 | No answer-to-source verification; RAG debit race |
| 10 | Eligibility | `api/compliance.py:323`, `procurement_math.py` | Deterministic turnover / 1x80-2x50-3x40 / bid capacity | 6 | Uses hardcoded rule not extracted threshold; MSE EMD waiver applied to **works** (GFR 170 covers goods/services; works exemption is tender/state-specific) |
| 11 | BOQ | `api/boq.py` | Extract + export | 3 | Formula injection in export; BOQ ingest never finalises → re-ingested forever |
| 12 | Corrigendum | `api/corrigendum.py` | — | 0 | **Dead**: nothing creates `CorrigendumChange` rows |
| 13 | Bid compiler | `api/generation.py`, `bid_compiler.py` | Deterministic forms + LLM methodology + 2-layer audit | 4 | Pre-fills false declarations (Form C "LD NIL", Form D all machines "Owned", Form E "NIL"); audit reads wrong key (`qc_plan`) |
| 14 | Credits | `api/plans.py`, frontend store | Ledger with idempotency keys | 3 | Debits only when browser calls `/plans/consume`; ingestion/compile/audit never charge; credits consumed after failed ingestion (seen live) |
| 15 | Admin | `api/admin.py` | CRUD + metrics | 3 | Invented metric fallbacks; settings stored but never read |

---

## 4. Production audit (live, 2026-12-15)

Infra: Render **free** web service `bidkaro-backend` (Oregon, Docker), Render **free** Postgres 16, Vercel projects `bidbharo` (prod alias `bidbharo.vercel.app`) + legacy `bidkaro`, `bidding-platform`. No Redis. `STORAGE_BACKEND=local`. Prod env has only `GROQ_API_KEY` for LLMs.

| Sev | Finding | Evidence | Fix |
|---|---|---|---|
| **P0** | **Postgres expires 2026-12-19 05:59 UTC (4 days)**. Free Render DBs are deleted after expiry → all users, tenders, ledger, payments lost | Render API `expiresAt` | Upgrade to paid Render Postgres (Basic-256mb) **or** `pg_dump` and migrate to Neon/Supabase **before Dec 18** |
| **P0** | **Every OTP / transactional email is rejected**: Brevo 401 "unrecognised IP address 74.220.48.202" | logs 2026-12-11 06:10, 2026-12-12 14:51 | Brevo → Security → Authorised IPs: disable IP allow-listing for API keys (Render egress IPs are shared/rotating) |
| **P0** | Groq model `llama-3.1-8b-instant` returns `model_not_found` on every tier-1 call; falls back to qwen | log 2026-12-12 15:02:04 | Update `MODEL_FAST_TEXT`; add startup model-availability check |
| **P0** | `.xls` BOQ ingestion crashes: `File is not a zip file` (openpyxl can't read BIFF). CPPP/NIC BOQs are `BOQ_xxxxx.xls` — the most common BOQ in India | log 2026-12-12 15:11:33 (`BOQ_2317177.xls`) | Read `.xls` with `xlrd` (or `python-calamine`), detect format by magic bytes not extension |
| **P0** | Scanned NIT "succeeds" with `chunk_count=0` — user sees an empty analysis and is charged | log 2026-12-12 15:02:05 (`Tendernotice_1.pdf`) | Fail loudly on 0 chunks; enable OCR in prod (Gemini key) or local Tesseract fallback |
| P1 | Credits consumed right after failed ingestion | `POST /api/plans/consume` 1 s after `direct_ingestion_failed` | Server-side metering on successful stage completion only |
| P1 | Uploads on ephemeral disk; 6 restarts in 36 h → files vanish | 6 `Application startup complete` 12-11 → 12-12 | `STORAGE_BACKEND=r2` (keys already in local env) |
| P1 | Cold start 29 s on `/api/health` | `curl` timing | Paid instance ($7/mo starter) or keep-warm; fix fastembed cache path |
| P1 | fastembed model downloaded on every boot (Docker pre-cache ineffective) | "Fetching 5 files" at each startup | Set `FASTEMBED_CACHE_PATH`/`HF_HOME` to the baked path in Dockerfile |
| P2 | `CORS_ORIGINS` lists old `bidkaro*` domains, not `bidbharo.vercel.app` (works only because Vercel proxies same-origin) | Render env | Clean list; custom domain |
| P2 | Frontend lacks CSP / X-Frame-Options; `/robots.txt`, `/sitemap.xml` serve SPA HTML | `curl -I` | `vercel.json` headers + real static files |
| P2 | Health check spam = 82% of log lines | 1,997 of 2,438 lines | Filter `/api/health` from access log |
| Good | `/docs` and `/openapi.json` disabled in prod; Postgres external access blocked (empty IP allow-list); prod JWT secret non-default | probes | keep |

Traffic signal (36 h of logs): 2 uploads, 2 Google logins, 1 Razorpay order created and none verified. Product is pre-traction — the right time to fix foundations.

---

## 5. Security — must-fix before taking real money / real tender data

All verified in code; details in A1 §3.1-3.4, A3.

1. `/api/auth/migrate` (`auth.py:676-728`): moves **all** tenders/docs/facts from any tenant whose `plan_tier == "free"` (i.e. every new customer) to the caller, given one tender UUID. → Only migrate from tenants with `is_anonymous` users **and** a signed guest-session token.
2. Admin by email list (`security.py:148`, `config.py:129`) incl. third-party domains, and `/register` issues a token without email verification. List is also shipped in the JS bundle (`AppShell.jsx:66-71`). → Role in DB only, set by migration/CLI; verified email required.
3. Google SSO (`security.py:174-269`): no `aud` check, accepts access tokens from any Google app, auto-links by email. → Verify ID token with `google-auth` against `GOOGLE_CLIENT_ID`, require `email_verified`.
4. Unauthenticated reads: `GET /api/tenders/{id}` (`tenders.py:299`), page images (`tenders.py:428`, publicly cacheable), SSE status (`tenders.py:410/500`), clause graph cross-tenant (`advanced_ai.py:164`), `/storage` static mount of every upload (`main.py:236`). → Tenant-scoped deps everywhere; signed, short-lived R2 URLs.
5. Razorpay webhook unsigned when `RAZORPAY_WEBHOOK_SECRET` empty outside production (`plans.py:998-1077`); prod has no webhook secret set → configure it; always verify; credit only via matching order.
6. `dev_otp` echoed when Brevo key absent (`email_service.py:384`). → Never in production builds.
7. `/api/admin/setup-db?key=<JWT secret>` (`main.py:251`) → delete; ship Alembic migrations (current migration file is 0 bytes).
8. Unhandled errors return `str(exc)` (`main.py:121`) → generic message + request id.
9. No `backend/.dockerignore` → local `docker build` bakes `.env` (with `VERCEL_TOKEN`, `RENDER_API_KEY`) into the image.
10. Rate limits & trial fingerprint trust client `X-Forwarded-For`; newsletter HTML unescaped; BOQ export formula injection; token in `localStorage` with no CSP.

**Recommended:** rotate `RENDER_API_KEY`, `VERCEL_TOKEN`, Razorpay and Brevo keys after fixing (they live in a plaintext `.env` symlinked at repo root).

---

## 6. Frontend — page ratings (detail in A4)

| Page / component | Score | Key problem |
|---|---|---|
| Landing | 4 | Unverifiable stats/testimonials; no prerender/SEO |
| Public chrome (header/footer) | 6 | OK |
| Blog / Contact / Privacy / Terms | 3 | Contact form sends nothing; no refund policy (Razorpay needs it); privacy too thin for DPDP Act |
| Guest trial `/try` | 4 | Not keyboard-operable |
| Auth | 5 | Marketing consent pre-ticked; OTP broken in prod (Brevo) |
| Onboarding wizard | 4 | State not user-scoped, survives logout (shared-PC leak); can't close until last step |
| AppShell | 5 | Hardcoded "Vault: 92% Match"; admin email list in bundle |
| Workspace | 3 | Crash (`refreshBackendTender` undefined, `Workspace.jsx:437`); first upload dead-end (empty state returns before intake modal) |
| Summary / Eligibility / Doc proof / BOQ / Compiler tabs | 4-5 | "Zero risks" shown on failed extraction; Stage-3 compile has no paywall |
| Corrigendum diff modal | 1 | Crashes app (4 undefined vars, `CorrigendumDiffModal.jsx:136-187`) |
| Standard forms / doc preview / JV calc | 2-4 | **Fake turnover/machinery/CA firm under user's company name** — legal risk |
| Dashboard | 5 | No pipeline/kanban, no deadlines view |
| Company Vault | 5 | Writes one 3-yr average as 3 identical yearly turnovers |
| Settings / Top-up / Payment success | 4-6 | "Cr" = credits next to ₹ crore (131 places) |
| Admin | 4 | Invented metrics |
| Store context / `api.js` | 3 / 4 | God context; 402/422 become "[object Object]"; network error logs user out |
| **Find Tenders (new, §8)** | 7 | Live data, real vault scoring, honest "estimate" labelling; still inline-styled like the rest |

Build: one 1,003.95 kB JS chunk (267.59 kB gz), no lazy routes. Lint: 31 errors (hooks after early return), ~322 warnings. Dead code ≈ 9,800 LOC (`src/pages/archive/` 6,034 LOC, unused CSS files, `recharts`).

---

## 7. Competition & positioning (detail in A5)

**Most threatening:** Tender247 + BidControl247 (data + AI + EMD/BG workflow), Grovia Tender (same pitch, evidence-linked eligibility, corrigendum re-scoring; ₹0/₹3,999/₹14,999 per month or ₹1,999/bid), Tender Sahayak AI (UPI + WhatsApp + 5 languages + GeM extension + L1 data; ₹999-4,999/mo), BidAssist (₹14k / 2 yrs feed + API), Minaions (free discovery, 20+ language OCR, price intel), BidCompass / TenderMaster AI (₹999 tier sets price ceiling).

**Where BidBharo is behind almost everyone:** discovery + alerts, award/L1 intelligence, EMD/BG ledger, bid pipeline, Hindi/regional, mobile/WhatsApp.
**Where it is at par:** compliance matrix, bid package, chat over tender.
**Where it can win:** deterministic eligibility math with clause citations (already built, needs honesty fixes), works-contractor depth (two-cover NIC/CPPP tenders, BOQ, corrigenda), UPI self-serve.

**Positioning:** *"AI bid desk for works contractors"* — civil/electrical/maintenance contractors bidding on state NIC + CPPP + IREPS. Second segment: consultants (multi-company). Third: GeM sellers (crowded).

**Pricing (₹/month, GST extra; annual = 10× monthly):** Free (2 analyses) · Starter ₹799 (20 analyses, 3 packages) · **Pro ₹2,499** (60 analyses, 10 packages, L1 data, EMD ledger, 3 users) · Business/Consultant ₹7,999 (5 company profiles, 10 users) · Enterprise from ₹2.5 L/yr. PAYG: ₹149/analysis, ₹999/bid package. Rename "credits" display unit away from "Cr".

**Market:** GeM ≈ ₹5 lakh crore FY26 (MSEs 47% of value, 68% of orders), ~25 lakh GeM sellers, 10.37 crore Udyam registrations, CPPP ≈ 1.77 lakh tenders/month. Consultants charge ₹1,500-5,000 per GeM bid — the spend to displace.

---

## 8. Tender listings — India Tenders Register (ITR) API

### 8.1 Can we buy API keys for BidBharo? **Yes — self-serve, no sales call.**
- Sign up at `https://indiatendersregister.com/signup` (name + email + emailed code). ₹50 free credit (~100 calls).
- **Prepaid wallet**, topped up via Razorpay: ₹500 / ₹5,000 / ₹50,000 (+18% GST). **₹0.50 per successful (HTTP 200) billed call**; errors and `202 waiting` are free; free reference endpoints (`/states`, `/categories`, `/sources`, `/enums`…). Cap: 100,000 calls/day/key.
- **Licence:** commercial use allowed, and you may *"show individual records to your own users and customers inside your product."* Needs a **written licence**: redistributing data as data, bulk publishing, or *"building a competing database."* BidBharo is a tender platform → **email `support@indiatendersregister.com` for a written licence before bulk-mirroring**. The live-proxy design built here (per-user search, no mirror) fits the self-serve terms.
- **Risk:** vendor is ~2.5 weeks old (domain 2026-11-29, Billion Insights Ventures Pvt Ltd, Noida, CIN U62090UP2026PTC241369), no reviews. Coverage claims (≈236 portals incl. CPPP, GeM, IREPS, state NIC, PSUs; 1.84 lakh live tenders; nightly refresh) are self-reported. → Keep the adapter interface vendor-neutral and line up a second source (BidAssist API, Tenderbook API, Tender84).
- **Cost model (ex-GST):** with the 10-minute cache, ~1 billed search per user filter change + 1 detail per import + 1 per downloaded document. 100 active users × 20 searches/day ≈ ₹1,000/day worst case; real usage with cache far lower. A nightly full sync for a future mirror ≈ ₹9.5k/month summaries, ~₹1.9 L/month with full details — only after a licence.

### 8.2 What was implemented in this audit
| File | Change |
|---|---|
| `backend/app/services/tender_feed.py` (new) | Async `ITRClient` (httpx): `search`, `tender`, `documents`, `download`, `fetch_file` (50 MB streaming cap). Bearer auth, allow-list of the 32 documented search params, error mapping (401/402/403/429 → 503 ops error, never leak wallet state; 404/410 → 404; 400 → 400), per-process 10-min TTL/LRU cache to avoid re-billing |
| `backend/app/api/discovery.py` (rewritten) | `GET /api/discovery/feed` (q, state, district, category, sector, dept, source, value range, closing window, MSE, EMD-exempt, sort, page, `qualified_only`) → live tenders + **real vault pre-qualification** (no more fake default company; returns `NEEDS_PROFILE` when vault is empty; labelled as CPWD-norm estimate; works-EMD not auto-waived). `GET /api/discovery/tender/{irn}` detail. `POST /api/discovery/{irn}/import` → dedup by IRN, creates Tender with real metadata, background-downloads NIT/bid doc/BOQ/corrigenda/spec (max `ITR_MAX_IMPORT_DOCS`), feeds them to the existing ingestion pipeline; marks tender `error` with a clear message if no document could be fetched. Background tasks held in a strong-ref set |
| `backend/app/core/config.py` | `ITR_API_KEY`, `ITR_BASE_URL`, `ITR_CACHE_TTL_SECONDS`, `ITR_MAX_IMPORT_DOCS` |
| `backend/app/main.py` | discovery router registered again (feature returns 503 "not configured" until `ITR_API_KEY` is set) |
| `backend/tests/test_discovery.py` (rewritten) | 4 tests, ITR mocked with `httpx.MockTransport`: error mapping + cache, 503 when unconfigured, vault-based verdicts + `qualified_only`, import dedup + doc-kind filter + 404. **4 passed** |
| `src/pages/TenderDiscovery.jsx` (rewritten), `src/App.jsx`, `AppShell.jsx`, `api.js` | "Find Tenders" page at `/discovery` + sidebar entry: search, state/type/closing/sort/MSE filters, real closing countdown, value/EMD formatting (₹ L / Cr), verdict reasons, source link, load-more pagination, inline error and "complete your vault" states. `vite build` passes, oxlint clean for the page |
| `.env.production.example` | ITR vars documented |

**To go live:** buy key → set `ITR_API_KEY` on Render → redeploy. Not yet verified against the real API (no key available); the client follows the published OpenAPI 3.1 spec (`itr_openapi.json`).

**Known gaps (next steps):** import does not charge credits server-side (same as upload today — fix with §10 metering); per-process cache (move to Redis/Postgres when Redis exists); no saved searches/alerts yet; ingestion still has the `.xls` and OCR P0s above, which matter more now because imported BOQs are `.xls`.

---

## 9. Target architecture (10/10)

**Runtime**
- API: FastAPI on a paid always-on instance (Render Starter / Fly / Railway), 2 workers, `/healthz` + `/readyz` (DB check).
- Jobs: durable queue (Postgres-backed **Procrastinate** or **arq** on managed Redis / Upstash). Every stage idempotent, keyed by `(document_id, stage, version)`. No `asyncio.create_task` for business work.
- Storage: R2 private bucket, signed URLs (≤5 min), tenant prefix enforced server-side.
- DB: managed Postgres (paid) with PITR; Alembic migrations as the only schema path; RLS (`tenant_id = current_setting('app.tenant_id')`) as defence-in-depth against IDOR.
- Observability: structlog JSON + request id, Sentry (FE + BE), OpenTelemetry traces for each pipeline stage, per-tenant LLM cost table, uptime alerts.

**Data model additions**
- `public_tenders` (global, unique `(source, source_tender_id)`, content hash, FTS + trigram + pgvector), `public_tender_documents`, `public_corrigenda`, `awards` (winner, L1 price) — the data moat.
- `bids` (tenant pipeline: discovered → shortlisted → preparing → submitted → opened → won/lost, owner, due dates), `emd_instruments` (EMD/BG/BSD, amount, expiry, refund status), `saved_searches` + `alerts` (WhatsApp/email), `team_members` + roles, `document_expiry` on vault docs, `content_library` (reusable answers).
- `tenders.public_tender_id` FK linking a workspace copy to its listing → automatic corrigendum detection when the listing changes.

**AI pipeline (honest by construction)**
1. Detect type by magic bytes; `.xls` via calamine/xlrd; DOCX tables; ZIP expansion with bomb limits.
2. Text layer → if `< N chars/page`, OCR (Gemini Flash vision, or Tesseract `hin+eng` fallback). Classify *after* text exists.
3. Section-aware chunking with clause numbers → `clause_ref` populated; no silent cap (paginate extraction).
4. Extraction with **Pydantic-validated structured output** (tool/JSON-schema mode), every requirement must carry `page` + verbatim snippet, verified by string match against source page; unverifiable → flagged, never invented.
5. Eligibility = deterministic math on *extracted* thresholds; LLM only explains.
6. Any model failure → explicit `FAILED` state shown to user, **no charge**. Delete or gate theater services (`swarm_review`, `voice_briefing`, `visual_drawing_detector`, `mock_committee`, `monte_carlo_ptw`) until real.
7. Eval harness: 50 real NIT/BOQ/corrigendum sets with gold labels; CI fails on extraction F1 regression.
8. Model routing: Gemini Flash for extraction/OCR, a strong model for drafting; replace the retired `llama-3.1-8b-instant` and review the dated defaults (`claude-3.5-sonnet`, `gemini-2.0-flash`, `o3-mini`); verify model availability at startup.

**Frontend**
- Lazy routes + route-level code splitting; React Query for all server state; split `BidKaroStoreContext` into auth / tenders / vault slices.
- Design system: Tailwind (or one token file) + Radix primitives for dialogs/menus/tabs (a11y for free); remove 2,409 inline styles progressively.
- IA: **Today** (deadlines, new matches, alerts) · **Find Tenders** · **Pipeline** (kanban) · **Workspace** (tabs in URL) · **Vault** (with expiry) · **EMD & BG** · **Billing** · Cmd-K palette.
- Hindi + English (react-i18next), glossary chips for EMD/PBG/BOQ/L1/Cover-1, cost shown on every paid button, credits shown as "credits" never "Cr".
- Marketing site prerendered (vite-ssg / Astro), per-page meta, real `robots.txt`/`sitemap.xml`, programmatic SEO pages from listings ("road tenders in Nashik").
- PWA + WhatsApp bot for alerts and "send me this tender's eligibility".

---

## 10. Implementation plan

### Week 0 — Emergency (do now, ~2 days)
1. **Back up and move the production DB before 2026-12-18** (upgrade plan or `pg_dump` → new managed Postgres, then repoint `DATABASE_URL`).
2. Brevo: disable IP allow-listing for the API key; send a test OTP.
3. Fix Groq model ID; add startup check.
4. `.xls` support + magic-byte detection; fail ingestion on 0 chunks; set `GEMINI_API_KEY` in prod to turn OCR on.
5. `STORAGE_BACKEND=r2` in prod.
6. Patch `/auth/migrate`, admin-by-email, Google `aud`, unauth tender/page/SSE/storage reads; delete `setup-db`; generic 500s; set `RAZORPAY_WEBHOOK_SECRET`; add `backend/.dockerignore`; fix `render.yaml` env names. Rotate keys.
7. Frontend crash fixes: `CorrigendumDiffModal`, `refreshBackendTender`, first-upload dead-end. Remove fabricated data from forms/preview/JV calc and the hardcoded name in `BidKaroStoreContext.jsx`.
8. Buy ITR key (start with ₹500 top-up), set `ITR_API_KEY`, smoke-test `/discovery`; email ITR for a written licence.

### Phase 1 — Trustworthy core (weeks 1-3)
- Server-side metering: atomic `UPDATE tenants SET credit_balance = credit_balance - :n WHERE id=:t AND credit_balance >= :n RETURNING …` per completed stage; refund on failure; remove client `/plans/consume` unlocks; 402 surfaced properly in `api.js`.
- Durable job queue + idempotent stages; remove GET-triggered recovery.
- Alembic baseline migration from current models; CI runs migrations on an ephemeral DB; isolated test DB fixture.
- Structured extraction with schema validation + page/snippet verification; remove regex "invented requirements" fallback; populate `clause_ref` and FTS column.
- Corrigendum flow: diff new corrigendum vs requirements → `CorrigendumChange` rows → re-score; auto-detect via ITR `/tender/{irn}/history`.
- Sentry + per-tenant LLM cost table; paid always-on instance.
- Tests: IDOR suite (every route × foreign tenant), webhook signature, credit race, ingestion golden files.

### Phase 2 — Win the works contractor (weeks 4-7)
- **Alerts**: saved searches on the feed → daily email + WhatsApp (Gupshup/Interakt/Meta Cloud API) digests of new matches with eligibility verdicts.
- **Pipeline kanban** + **Today** page (deadlines, pre-bid meetings, corrigenda).
- **EMD/BG ledger** with expiry/refund reminders; vault document expiry reminders (GST, PAN, Udyam, ISO, labour licence, solvency).
- Evidence-linked eligibility: each requirement → vault document proving it, with page preview.
- Hindi UI + Hindi summaries; glossary; mobile PWA.
- Remove/hide theater services; honest empty/failed states everywhere.
- Frontend foundation: React Query, lazy routes, Radix dialogs, Tailwind tokens; fix the 31 lint errors; a11y pass (focus, labels, Esc).

### Phase 3 — Data moat & scale (weeks 8-12)
- Licensed ingestion into `public_tenders` (after ITR written licence or second vendor); nightly sync with change detection; Postgres hybrid search.
- **Award / L1 intelligence**: ITR `/awards/search`, `/winners/search` → "who wins in your category/district, at what discount to estimate" → bid-price guidance on BOQ.
- Consultant mode: multiple company profiles per account, team roles, approvals.
- Content library (reusable methodology/answers), version history.
- Programmatic SEO pages from listings; prerendered marketing site; refund policy + DPDP-grade privacy policy.
- Pricing relaunch per §7.

### Success metrics
- Ingestion success rate ≥ 98% on the eval set (incl. `.xls`, scanned PDFs); extraction F1 ≥ 0.9 on eligibility clauses.
- Time from "Find Tenders" click to eligibility verdict on documents < 3 min.
- Zero cross-tenant access in the IDOR suite; zero charges on failed stages.
- p95 API latency < 500 ms warm; no cold starts.
- Weekly active contractors, alerts → imports conversion, free → paid conversion, bids submitted via BidBharo.

---

## 11. Ratings: before → target after plan

| Area | Now | After Wk0 | After Ph1 | After Ph3 |
|---|---|---|---|---|
| Security | 2 | 6 | 8 | 9 |
| Reliability | 2 | 5 | 8 | 9 |
| AI pipeline accuracy | 3 | 4 | 7 | 9 |
| Frontend UX | 4 | 5 | 6 | 9 |
| Differentiation | 3 | 4 (live feed) | 5 | 9 (alerts + award intel + Hindi) |
| **Overall** | **3.5** | **5** | **7** | **9** |
