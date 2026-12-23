# BidBharo 10/10 plan

**Goal:** make every feature after sign-in correct, honest and finished, so a contractor can rely on the verdict and submit the bid file.

**Approval:** founder, 23 Dec 2026: build all phases without stopping. Hosting, domain and deployment are out of scope for now.

## Constraints

- Landing and all public pages (`src/screens/public/`, `src/app` theme, `src/ui/tokens.css` values) stay as they are. Ask before touching them.
- Keep the theme. Signed-in screens may improve using the existing tokens and UI kit.
- `docs/ROADMAP_STATUS.md` holds the business rules. Prices do not change in this plan.
- The server decides every charge, in `services/credits.py`. A failed or empty result is never charged.
- Never invent a fact. Unknown is shown as unknown with what is needed to settle it. Every verdict row carries a page and quote, or says that it has none.
- Every fixed defect gets a test that failed before the fix.
- Schema: an Alembic revision plus the same idempotent statement in `schema_patches.py`.

## Workstreams (each owns its files)

### 1. Reading (`ingestion`, `document_classifier`, `money_parse`, `rag*`, `embeddings`, `lexical_sieve`)
- [x] Tenders that mention PAN, Aadhaar, licences, GST or Udyam are accepted; Hindi NITs are accepted.
- [x] A second upload never erases a good read. Reads never leak through a cross-tenant cache.
- [x] Scanned pages are read before pages are selected; long documents are read whole, not the first pages.
- [x] DOCX tables and GePNIC BOQ sheets are read correctly. All Indian money formats parse.
- [x] Ask: working full-text search in English and Hindi, streaming, saved conversation, no charge without an answer.
- [x] Golden set with an accuracy score, run by the test suite.

### 2. Verdict (`compliance*`, `procurement_math`, `company`, `corrigendum`, Eligibility and Changes tabs, company screens)
- [x] Certificates match by standard, not by shared words. Similar work compares nature of work.
- [ ] ELIGIBLE is impossible while a mandatory row is unresolved. Bid capacity counts only when the tender asks for it.
- [ ] MSE relief is applied only where it applies; a denial in the tender wins.
- [x] No invented completion years, expiry dates or other company facts.
- [x] Pre-bid letter asks neutral questions and never reveals the bidder's shortfall.
- [x] A corrigendum shows what changed and re-checks the verdict with the full rules.
- [x] "What would make me eligible": gaps with the exact shortfall, JV and relief routes.

### 3. Bid pack (`generation`, `bid_compiler`, `boq`, Bid file and BOQ tabs)
- [x] The tender's own annexures and forms, filled from company facts, blanks marked, clean Word formatting.
- [x] Forms B to F generated where the tender uses them.
- [ ] Rejection shield: cover split, price leak, signature, stamp, expiry, page and size checks.
- [x] BOQ pricing: totals in words, abnormally low bid warning, performance security effect.

### 4. Platform and growth (`plans`, `auth`, `security`, `team`, `alerts`, `tenders`, `trial`, `whatsapp`, `market_intel`, `admin`, `email`)
- [ ] Payments: only captured payments give credits; refunds and disputes reverse them.
- [x] Sign-in audience check, guest limits, signed WhatsApp webhook, file removal on delete.
- [x] Team invites and roles; consultant desk: one login, several client companies.
- [x] EMD recovery letters with dates and escalation. Annual pass gives what it says.
- [x] Honest empty states for tender feed and award data.

### 5. Screens (Ask, Today, Tenders, layout, mobile)
- [x] Ask becomes a proper chat with streaming, saved history and citations beside the answer.
- [x] No sideways scroll at 390 px on any signed-in page.

### 6. Integration
- [ ] CI running the four checks. Locked Python packages.
- [ ] Independent review of the whole branch, fixes, browser walkthrough at desktop and phone width.
- [ ] `docs/ROADMAP_STATUS.md` updated; audit scores re-measured honestly.
