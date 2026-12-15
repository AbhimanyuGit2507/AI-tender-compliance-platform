# Backend API Audit — tenders/company/compliance/boq/corrigendum/generation/rag/advanced_ai/trial/newsletter/discovery

Scope: `backend/app/api/*.py` (listed modules), `app/main.py`, `app/core/security.py`, `app/models/models.py`, plus spot checks in `services/storage.py`, `services/clause_graph.py`, `services/rag_hybrid.py`, `services/redis_events.py`, `core/rate_limiter.py`, `core/database.py`, `api/plans.py` (credit consume), `api/auth.py` (anonymous session). Read-only. No `.env` values read.

Severity: CRIT / HIGH / MED / LOW.

---

## 0. Auth & tenant model (baseline)

- `core/security.py:89-107` `get_current_user` trusts JWT claims only (`sub`, `tenant_id`, `role`, `is_anonymous`). No DB lookup. Consequences:
  - **No `is_anonymous` rejection** despite docstring "Anonymous users get a 401" (`security.py:93-94`). Anonymous tokens from unauthenticated, un-rate-limited `POST /api/auth/anonymous` (`auth.py:612`) carry `role="owner"` and pass every `get_current_user` route. **CRIT** (see §3).
  - Tenant suspension (`Tenant.is_active`, `models.py:57`) never enforced on any in-scope route (grep: no `is_active` checks outside admin/newsletter). Suspended tenants keep full API access for token lifetime (24h, `security.py:19`). HIGH.
  - Role changes / user deletion not effective until token expiry. No revocation list.
- `require_role` (`security.py:125`) exists but is **used by zero in-scope endpoints**. Roles `owner|member|viewer` (`models.py:80-82`) are decorative: a `viewer` can delete tenders, overwrite vault, spend credits. MED.
- `get_optional_user` (`security.py:110-122`) swallows invalid/expired tokens and returns `None` → callers that branch on `user` silently fall into the "anonymous" path (exploited in §2 `get_tender`).
- `verify_google_token` (`security.py:174-269`) never checks `aud`/`azp` against our client id; accepts any Google ID token or access token minted for **any** OAuth client → token-substitution account takeover (out of strict scope, but HIGH). Also `security.py:268` leaks exception text.
- `config.py:129` default `admin_emails` includes third-party domains (`director@shivalikinfra.in`, `director@larsen-infra.in`). `require_admin_user` (`security.py:148-156`) grants admin by email match → whoever controls/registers those addresses is admin. HIGH (verify signup requires verified email).
- Tenancy model: every user-data table carries `tenant_id` (no Postgres RLS). Isolation is 100% application-level `WHERE tenant_id = :t`. `parsed_artifacts` is a **global** SHA-256 cache (`models.py:110-122`) shared across tenants (existence oracle; low).

## 0b. main.py / routers mounted

`main.py:16-30, 221-233` mounts: auth, trial, tenders, rag, compliance, boq, corrigendum, company, generation, advanced_ai, plans, admin, newsletter. **discovery not imported/mounted** (confirmed; file `api/discovery.py` is dead code). `api/__init__.py:1-23` imports/exports a stale subset (no trial/newsletter/admin/advanced_ai/discovery) — harmless but misleading.

main.py issues:
- `main.py:116-123` global exception middleware returns `"detail": str(exc)` for **every** unhandled exception → leaks SQL statements/params (IntegrityError, DataError on oversize strings), file paths, library internals. HIGH.
- `main.py:251-265` `POST /api/admin/setup-db?key=...` compares query param against `settings.app_secret_key` — **the JWT signing key**. Key travels in URL (proxy/access logs, browser history); `!=` not constant-time. Anyone who sees the key can forge JWTs for any tenant/role. HIGH. Use separate secret, header, `hmac.compare_digest`, or remove.
- `main.py:236-243` if `storage_backend == "local"` (the default, `config.py:43`) `/storage` is a **public unauthenticated StaticFiles mount** of all tenant uploads + generated bids. Keys are `tenant/tender/rand8_name` (`storage.py:105-109`); `LocalStorageBackend.presigned_url` returns `/storage/{key}` (permanent, unauth) and `get_tender` returns `docx_storage_key` (`tenders.py:389`), `compile` returns `storage_key` (`generation.py:215`). Any leaked key = permanent public link. HIGH if Render runs local storage (also ephemeral disk → data loss on restart).
- `main.py:140-195` auth rate-limit middleware keys on first `X-Forwarded-For` value (client-controlled) → bypass by rotating header; opens a new Redis connection per request; fails open. `/api/auth/anonymous` not covered.
- `main.py:213` `allow_origin_regex=r"https://.*\.vercel\.app"` + `allow_credentials=True` → any Vercel-hosted site is a trusted origin. Low today (Bearer tokens, not cookies) but dangerous if cookie auth is added.
- `main.py:57-65` `Base.metadata.create_all` on every boot — schema drift vs Alembic, no column migrations.

---

## 1. Module inventory

### tenders.py (`/api/tenders`)
| Method/Path | Auth | What | Services |
|---|---|---|---|
| POST `/upload` (`:34`) | **optional** | create Tender + TenderDocument per file, store blob, dispatch Celery or `asyncio.create_task(run_direct_ingestion)` | storage, Celery `ingest_document_task`, `ingestion.run_direct_ingestion`, redis_events |
| GET `` (`:199`) | user | list 50 newest tenders + req counts; **side effect**: re-queues "stale" tenders | ingestion |
| GET `/{id}` (`:292`) | **optional** | tender + docs + requirements + gendocs + compliance | — |
| GET `/{id}/pages/{n}/image` (`:410`) | **optional, unused** | render PDF page to PNG w/ highlight (PyMuPDF) | storage, fitz |
| GET `/{id}/status` (`:500`) | **optional, unused** | SSE progress stream | redis_events |
| POST `/{id}/process` (`:525`) | user | re-run ingestion for all docs | ingestion |
| DELETE `/{id}` (`:571`) | user | delete tender + children (not blobs) | — |
| POST `/{id}/transfer-to-vault` (`:600`) | user | copy LLM summary to CompanyFact as `verified`, delete tender | — |

### compliance.py (`/api/compliance`)
GET `/{id}` (`:199`) matrix + eligibility; POST `/{id}/check` (`:612`) deterministic evaluator `evaluate_compliance_for_tenant` (`:323`, also called post-ingestion); GET `/{id}/pre-bid-queries` (`:626`). Services: `procurement_math` (bid capacity, similar work, MSME). No LLM.

### boq.py (`/api/boq`)
GET `/{id}` (`:26`), GET `/{id}/export` (`:55`) openpyxl xlsx.

### corrigendum.py (`/api/corrigendum`)
GET `/{id}` (`:24`) diff cards; POST `/{id}/apply` (`:52`) supersede requirements/chunks.

### generation.py (`/api/generation`)
POST `/{id}/compile` (`:39`) BidCompilerService (deterministic letters + LLM methodology/QC-HSE + two-layer LLM audit) → DOCX → storage → GeneratedDocument; GET `/{id}/documents` (`:222`); POST `/{id}/audit` (`:252`) LLM audit; GET `/{id}/download/{doc_id}` (`:335`).

### rag.py (`/api/rag`)
POST `/{id}/query` (`:35`) HybridRAGService (FTS + pgvector + rerank + LLM), deducts 1 credit. Docstring advertises `/stream` (`:4`) — not implemented.

### advanced_ai.py (`/api/advanced`)
POST `/{id}/swarm-review` (`:51`, ParallelSwarmReviewBoard, 4 LLM calls); POST `/{id}/monte-carlo-ptw` (`:69`, numpy sim); POST `/{id}/mock-committee` (`:99`, LLM); GET `/{id}/voice-briefing` (`:127`, template); GET `/{id}/precedence-graph` (`:156`, StatutoryClauseGraphEngine).

### company.py (`/api/company`) — 1437 lines, 16 endpoints
GET/PUT `/vault` (`:163`, `:389`); POST `/projects`, DELETE `/projects/{id}` (`:518`, `:556`); POST `/certificates`, DELETE `/certificates/{id}` (`:580`, `:616`); GET `/credits` (`:656`, ledger + paid invoices); GET/POST `/facts` (`:722`, `:739`); POST `/upload-old-bid` (`:785`, fitz + LLM extract); GET/POST/DELETE `/documents` (`:978`, `:1008`, `:1261`, OCR via LLM for images, fitz/docx text, regex + LLM extract, auto-upsert CompanyFacts); GET/PUT `/letterhead` (`:1291`, `:1308`); POST `/letterhead/upload` (`:1342`, fitz rasterize + Pillow → base64 data URL in JSONB). Services: `llm_router` (generate/complete/ocr_page).

### trial.py (`/api/trial`) — public
GET `/status` (`:99`), POST `/analyze` (`:136`) PDF → fitz/pdfplumber text → LLM JSON summary. Limit: 1 per sha256(XFF-IP+UA) per 24h.

### newsletter.py (`/api/newsletter`)
POST `/subscribe` (`:49`, public, DB upsert + Brevo contact + confirmation email); POST `/unsubscribe` (`:121`, public); GET/PATCH `/preferences` (`:164`, `:186`, user).

### discovery.py (`/api/discovery`) — NOT MOUNTED
GET `/feed` (`:183`), POST `/{external_id}/import` (`:369`). See §7.

---

## 2. IDOR / tenancy holes

| # | Sev | file:line | Hole | Exploit |
|---|---|---|---|---|
| T1 | **HIGH** | `tenders.py:299-302` | `get_tender` adds tenant filter **only if `user`**; unauth or bad/expired token → `get_optional_user` returns None → no filter. Child queries `:308-336` filter by `tender_id` only. | `curl /api/tenders/<victim-uuid>` with no/garbage Authorization returns victim's requirements, compliance rationale + company values, generated-doc storage keys. UUIDs leak via URLs (`/workspace/{id}`), Referer, logs, screenshots, support tickets. |
| T2 | **HIGH** | `tenders.py:428-440` | page-image endpoint never filters by tenant even when authenticated; `user` unused. | Anyone renders any tenant's tender PDF page-by-page: `GET /api/tenders/<id>/pages/1..N/image`. Response also marked `public, max-age=86400` (`:489`) → shared caches/CDN may store it. |
| T3 | **HIGH** | `advanced_ai.py:164` + `services/clause_graph.py:66,71` | `StatutoryClauseGraphEngine(db, tender_id)` gets no tenant; queries TenderRequirement & CorrigendumChange by `tender_id` only; returns `exact_snippet` / `updated_text` (`clause_graph.py:89,102,120,131`). | Authenticated user from tenant A (or any anonymous token, §3) calls `GET /api/advanced/<B-tender>/precedence-graph?topic=a` → leaks B's clauses & corrigenda text. Vary `topic` to dump. |
| T4 | MED | `tenders.py:500-522` | SSE `/status` subscribes to `tender_events:{id}` with no auth/tenant check. | Unauth watcher sees victim's ingestion progress/errors/extra payload (`redis_events.py:69-75`); also unbounded long-lived connections (DoS). |
| T5 | MED | `tenders.py:50-57` | Anonymous upload uses random `tenant_id` with **no Tenant row**; `Tender.tenant_id` FK (`models.py:133-135`) → IntegrityError → 500 with SQL in body (main.py leak). If FK absent (old schema) the tender is orphaned but readable via T1/T2. | Endpoint is either broken or leaks; either way anon upload path should be removed or bound to the anon tenant from `/auth/anonymous`. |
| T6 | LOW | `corrigendum.py:79-83` | `UPDATE tender_requirements WHERE id = change.target_req_id` without tenant/tender filter. `target_req_id` comes from ingestion (LLM output), not user input. | Defense-in-depth: a poisoned corrigendum mapping could supersede another tenant's requirement. Add `TenderRequirement.tender_id == tender_id, tenant_id == user.tenant_id`. Also `apply` never verifies tender ownership (relies on change rows filtered by tenant → empty set, OK). |
| T7 | LOW | `corrigendum.py:92` | `ilike(f"%{change.field_name}%")` — LLM-derived field_name not escaped; `%`/`_`/short strings supersede many chunks. | Data-integrity, not cross-tenant (scoped by tender_id). |
| T8 | LOW | `generation.py:168-170`, `advanced_ai.py:143-145`, `tenders.py:222,542-543` | Child queries by `tender_id` only. Parent tender ownership verified first → safe today; fragile pattern. | Add tenant predicate everywhere for defense-in-depth / future RLS. |
| T9 | LOW | `models.py:110` | Global `parsed_artifacts` cache keyed by SHA-256 shared across tenants. | Timing/instant-"done" oracle: tenant A can test whether some tenant already uploaded an exact file. |

Verified OK (tenant-scoped): `tenders.py` list/process/delete/transfer; compliance all three; boq both; corrigendum GET; generation compile/documents/audit/download (download filters `id`+`tender_id`+`tenant_id`, `generation.py:343-349`); rag (service filters `kc.tenant_id`, `rag_hybrid.py:261,275,288,323`); advanced swarm (`swarm_review.py:75,98,104`), monte-carlo, mock-committee, voice-briefing; all company.py endpoints (every select/delete has `CompanyFact/CompanyDocument.tenant_id == user.tenant_id`); newsletter preferences (by `user.user_id`).

File download/serve endpoints: `generation.py:335` (OK), `boq.py:55` (OK), `tenders.py:410` (T2, broken), `/storage` static mount (main.py:236, unauth).

---

## 3. Authz, plan & credit gating

- **CRIT — Credit gating is client-side only.** Credits are debited only by `POST /api/plans/consume` (`plans.py:268`, correctly `with_for_update` `:309`) and `rag.py`. Expensive endpoints never check/deduct: upload+ingestion (`tenders.py:34`, `:525` re-process), `generation.py:39` compile (LLM methodology + QC/HSE + audit), `generation.py:252` audit, `advanced_ai.py:51` swarm (4 LLM calls), `:99` mock-committee, `company.py:785` old-bid LLM, `company.py:1008` document LLM/OCR. Nothing server-side checks that `stage3_compile` etc. was unlocked for the tender (grep: `stage3_compile` only in plans/admin/company labels). Exploit: call `/api/generation/<id>/compile` directly → unlimited free bids.
- **CRIT — Anonymous tokens are full accounts.** `POST /api/auth/anonymous` (`auth.py:612`) is unauthenticated, has **no rate limiter** (other auth routes do, `auth.py:131..788`), creates a Tenant+User `role=owner` and a 2h JWT. `get_current_user` doesn't reject `is_anonymous`. Combined with the above: script → unlimited tenants → unlimited free LLM (ingestion, compile, swarm, mock-committee, company doc OCR) + unbounded DB growth. Add `require_registered_user` dep, rate-limit `/anonymous`, gate LLM work on credits.
- **HIGH — RAG credit double-spend / lost update.** `rag.py:47-52` reads `credit_balance` without lock, runs multi-second LLM (`:65`), then `tenant.credit_balance = max(0, balance - 1)` (`:77`) — ORM writes an absolute value computed from a stale read. N parallel requests at balance=1 all pass the check; all write 0 → N-1 free queries; concurrent writes also clobber unrelated top-ups (plans/razorpay webhook writes between read and commit are lost). Also `max(0, …)` hides overdraft. Fix: reserve first with `UPDATE tenants SET credit_balance = credit_balance - :n WHERE id=:t AND credit_balance >= :n RETURNING credit_balance` (or `with_for_update` + commit before LLM), refund on failure, idempotency key per request.
- `plans.py:292-297` idempotency check is SELECT-then-INSERT (unique index on `idempotency_key` makes the second commit fail → 500 rather than double charge; acceptable but should catch IntegrityError). `body.tender_id` not verified to belong to tenant (out of scope).
- `compliance.py` credit-guard (`:183-196`) is advisory only — returned to client, never enforced by generation.
- Role checks: none in scope (viewer can mutate everything). Tenant suspension unenforced (§0).
- Self-attested data marked `verified`: `company.py:417,428,539,600,761,775`, `tenders.py:640,653` (LLM summary → `verified`), `company.py:1137,1151,1228` (LLM-extracted from uploaded doc → `verified`, overwriting user-entered facts). Compliance verdicts then treat these as truth. Business-logic integrity issue (prompt-injectable PDF can set `max_turnover_a`).

---

## 4. Upload validation

| Endpoint | Size | Type check | Filename | Notes |
|---|---|---|---|---|
| `tenders.py:34` | 50MB/file **after** full `await file.read()` (`:81-83`); **unlimited file count**; no request-body cap | extension only (`:74-79`), `.zip` allowed but never unpacked (`ingestion.py:1035` just maps mime) | `make_storage_key` sanitizes (`storage.py:107` `[^\w.\-]`→`_`, 100 chars, rand8 prefix) → traversal-safe | Render free (512MB) OOM with a few concurrent 50MB uploads; `file.content_type` (client) stored as blob content-type (`:109`); `tender_title` unbounded vs `String(512)` → DataError 500 leak. No per-tenant quota. |
| `company.py:785` | 25MB after full read | none; fitz attempt then raw-bytes decode | n/a (not stored) | sync fitz in async handler |
| `company.py:1008` | 25MB after full read | extension-based branch only; `mime_type` from client stored | stored raw in DB `String(512)` (overflow → 500) | `category`/`doc_type` free text (`String(64)` overflow → 500); original file **not stored** (only 20k chars text) |
| `company.py:1342` | 5MB | PDF by name/mime; Pillow re-encode — **on Pillow failure falls through with raw bytes and client mime** (`:1400-1404`) → arbitrary content stored as `data:<client-mime>;base64` | n/a | `PUT /letterhead` (`:1308`) accepts arbitrary unbounded `header_image_data_url`/`footer_image_data_url` strings (no scheme/mime/size check) → multi-MB JSONB loaded by every `select(CompanyFact)` (vault, compliance, generation, swarm). Pillow decompression bomb guard is default only. |
| `trial.py:136` | 20MB after full read | `.pdf` extension only | n/a | trial slot consumed **before** validation (`:149` vs `:164-179`) |

No magic-byte sniffing anywhere. No per-tenant storage quota. No AV scan. PyMuPDF parses untrusted PDFs in-process (CVE surface; consider subprocess/worker isolation + timeouts).

---

## 5. Error leakage, background work, blocking, N+1, pagination

**Error leakage**
- `main.py:121` global `detail=str(exc)` (HIGH; see §0b).
- `advanced_ai.py:63` `detail=str(e)` on ValueError; `:66` `f"Swarm review failed: {e}"`.
- `company.py:1380` `f"Could not convert PDF letterhead to image: {e}"`.
- `security.py:268` Google verify error text.
- Unhandled → leaked via middleware: `tenders.py:433,438` `scalar_one_or_none()` raises `MultipleResultsFound` when a tender has >1 nit/tender doc (normal for multi-file uploads) → page images broken + leak; `generation.py:355` local `storage.get` raises FileNotFoundError (not 404); `company.py:411,1125,753,1303` `scalar_one_or_none` on non-unique `fact_key` (no unique constraint; `tenders.py:647` and `company.py:1212` insert duplicates) → vault PUT 500s after a transfer-to-vault; `company.py:1170-1210` `float()/int()` on LLM strings ("50 Cr") → ValueError 500; `generation.py:150-163` `re.sub` with user-supplied replacement text containing `\1`/`\g` → `re.error` 500.
- Bug: `tenders.py:461,466` uses `re` but `re` is **not imported** in tenders.py → every highlight request → NameError → 500 "Failed to render page image".

**Background tasks (lost on restart / unbounded)**
- `asyncio.create_task(run_direct_ingestion…)` fire-and-forget: `tenders.py:168`, `:231`, `:550`; `main.py:51`. No reference kept (tasks can be GC'd), no concurrency limit, lost on Render restart/sleep (free plan sleeps after 15 min idle).
- `tenders.py:216-257` **GET /api/tenders re-dispatches ingestion** for every tender stuck >3 min on *every* list call; `updated_at` not bumped → each poll spawns duplicate LLM ingestions (cost amplification, race on same doc).
- `tenders.py:525` `/process` re-ingests all docs on demand, no dedupe, no credits.

**Sync blocking in async handlers** (event-loop stalls on single-worker free dyno)
- PyMuPDF: `tenders.py:450-484` (150 DPI render), `company.py:799-801`, `:911-912`, `:1373-1376`; `trial.py:309-325,334` (fitz + pdfplumber, `extract_text()` called twice per page `:324`).
- Pillow resize/encode `company.py:1385-1399`; python-docx `company.py:920`.
- openpyxl build/save `boq.py:80-165`; DOCX compile `generation.py:181`.
- numpy Monte Carlo up to 50k×25 × 26 rebate steps `advanced_ai.py:95` / `monte_carlo_ptw.py:71-91`.
- Use `await asyncio.to_thread(...)` or move to worker.

**N+1 / heavy queries**
- `compliance.py:516-522` one SELECT per requirement inside loop (upsert) — and no unique `(tender_id, requirement_id)` → concurrent `/check` inserts duplicates.
- `company.py:404-431` `_upsert_fact` one SELECT per field (~25 round trips per vault PUT); same at `:1118`.
- `corrigendum.py:76-96` one UPDATE per change.
- `tenders.py:220-222` per-stale-tender doc query + `storage.get` of full blob just to test existence (`:229`).
- `select(CompanyDocument)` loads `extracted_text` (20k chars each) for every compliance/vault call (`compliance.py:215,351`, `company.py:291`) — use `load_only`.
- `select(CompanyFact)` loads base64 letterhead JSONB on every call (see §4).

**Pagination**: none on `tenders.py:199` (hard `limit(50)`, no cursor), `company.py:722` facts, `:978` documents, `generation.py:222`, `corrigendum.py:24`, `boq.py:26`, `compliance.py:199`, `tenders.py:292` (unbounded requirements/gendocs/compliance), `company.py:669` ledger hard-limited 40.

**Other**
- BOQ xlsx **formula injection**: `boq.py:128-137` writes `item.description`/`remarks` (from tender PDF/LLM — attacker-controllable by a malicious tender doc) via `ws.append`; openpyxl stores strings starting with `=` as formulas → DDE/`HYPERLINK` payloads in exported file. Prefix `'` or set `data_type='s'`.
- Header injection-ish: `boq.py:166-171` filename from `tender.reference_no`; `generation.py:359` from `doc.doc_type` (user `body.doc_type`, unvalidated) — non-latin-1 chars crash header encoding; quotes break the header.
- `generation.py:81` `doc_type` free text, not enum-validated.
- `tenders.py:571-597` delete leaves blobs in storage (no `storage.delete`) — orphaned tenant data (privacy/DPDP issue).
- `company.py:1278-1283` deleting a company document deletes **all facts whose `source_doc_id` was re-pointed** by upsert (`:1136`) → wipes user's manually-entered GSTIN/PAN/turnover. Data loss.
- `company.py:1235` fabricates certificate expiry `2028-03-31` when unknown → compliance marks cert valid. Correctness risk.
- `company.py:888-891` exceptions (incl. commit failure) swallowed, response still "success" with non-zero count; session left dirty.

---

## 6. trial.py & newsletter.py (unauth abuse)

**trial.py**
- Fingerprint = sha256(first `X-Forwarded-For` value + UA[:120]) (`trial.py:27-35`). Both client-controlled → rotate UA or XFF per request = unlimited free LLM analyses (HIGH cost abuse). On Render the real client IP is the **last** proxy-appended XFF hop, not the first.
- No global/IP-independent budget, no CAPTCHA/Turnstile, no daily spend cap.
- Redis fallback `_MEMORY_TRIAL_STORE` (`:38`) per-process, unbounded growth (spoofed keys → memory DoS), reset on restart.
- 20MB PDFs parsed synchronously (fitz + pdfplumber twice) on event loop — 1 request can stall the API for seconds; cheap DoS.
- New Redis connection per call (`:50`, `:107`).
- Prompt injection irrelevant (output only to caller), but LLM token cost per call bounded (8k chars in, 800 out) — fine; volume is the issue.
- Fix: Turnstile + real-IP from trusted proxy + global daily cap + run parse in thread + validate before consuming slot.

**newsletter.py**
- `POST /subscribe` (`:49`) public, **no rate limit, no CAPTCHA, no double opt-in token**: sends a confirmation email to any address (`:105-110`) and upserts Brevo contact with all opt-ins `True` (`:90-97`) → email bombing victims from our domain, Brevo quota burn, sender-reputation damage, list poisoning (DPDP/consent issue: consent recorded without verification).
- **HTML injection into outbound email**: `name`/`company` interpolated unescaped (`email_service.py:928-934` `<strong>{first_name}</strong>{company_display}`) → attacker crafts phishing links/content delivered by our trusted sender to arbitrary recipients. HIGH.
- `name`, `company` unbounded; `source` unbounded vs `String(64)` (`models.py:624`) → 500 + SQL leak.
- `POST /unsubscribe` (`:121`) public, unauth, no signed token: anyone can unsubscribe anyone, including flipping registered users' `marketing_opt_in/newsletter_opt_in` (`:142-147`) and Brevo state. MED. Use HMAC-signed unsubscribe links (also required by RFC 8058 one-click).
- Every request does a Brevo API call inline → slow, amplifies abuse.

---

## 7. discovery.py & tender-listing feed design

**What it was**: pure **dummy data**. `BENCHMARK_DISCOVERY_TENDERS` (`discovery.py:42-~146`) = 6 hardcoded fake tenders (GeM/CPPP/State PWD labels, fabricated reference numbers, `closing_at = datetime.now() + Nd` evaluated at import time so dates drift with process uptime). No tables, no scraper, no external calls.
- `GET /feed` (`:183`): in-memory filter by `q/portal/category/qualified_only`; computes per-tender qualification from tenant's CompanyFacts using `procurement_math` (bid capacity, similar work, MSME exemption).
- `POST /{external_id}/import` (`:369`): looks up constant list, dedupes by `(tenant_id, reference_no)` (`:385-391`, no unique index → race dupes), creates Tender `status="ready"`, `readiness_score=78` (hardcoded, `:412`), portal/category/location stuffed in `summary_jsonb` (`:414-419`), plus **fabricated** TenderRequirements (turnover, similar work, EMD), a BOQItem and ComplianceResults (`:425-508`). No documents, no chunks → RAG empty.
- Router unmounted in `main.py`; file should be deleted or moved to `/fixtures`.

**Current Tender model** (`models.py:129-167`): `id, tenant_id, title, reference_no, authority, closing_at, estimated_value_inr, emd_inr, pbg_percent, contract_period_years, evaluation_type, readiness_score, status, summary_jsonb, created_at, updated_at`. **No** `source/portal/external_id/source_url/published_at/location/category/state`. Tender is tenant-owned (a workspace copy), not a public listing.

**What a real feed needs** (GeM / CPPP eprocure.gov.in / state NIC GePNIC portals / aggregator API):

Tables (global, not tenant-scoped):
- `public_tenders`: `id uuid`, `source` (enum: gem, cppp, gepnic_<state>, ireps, aggregator_x), `source_tender_id` (portal Tender ID e.g. `2026_PWD_123456_1`), `reference_no`, `title`, `organisation_chain` (ministry > dept > division), `authority`, `state`, `district`, `location_text`, `category`/`product_category`, `cpv_or_gem_category`, `tender_type` (open/limited/EOI), `form_of_contract`, `estimated_value_inr`, `emd_inr`, `tender_fee_inr`, `published_at`, `doc_download_start`, `bid_submission_end` (closing), `bid_opening_at`, `prebid_meeting_at`, `status` (active/closed/cancelled/awarded), `source_url`, `raw_jsonb`, `content_hash`, `first_seen_at`, `last_seen_at`, `last_changed_at`, `search_tsv tsvector`, `embedding vector(384)`.
  - Dedupe: `UNIQUE (source, source_tender_id)`; cross-source dedupe via normalized `(reference_no, authority_norm, closing_date)` → `canonical_id` self-FK; `content_hash` to detect changes.
- `public_tender_documents`: `public_tender_id`, `filename`, `source_url`, `sha256` (→ existing `parsed_artifacts` cache), `fetched_at`, `size`, `kind` (NIT/BOQ/corrigendum).
- `public_tender_corrigenda`: `public_tender_id`, `published_at`, `title`, `doc_url`, `changes_jsonb` (deadline extensions feed alerts).
- `ingestion_runs`: `source`, `started_at`, `finished_at`, `pages_crawled`, `new`, `updated`, `errors_jsonb`, `cursor` (resume).
- `tenant_saved_searches` / `alert_subscriptions`: `tenant_id`, `query`, `filters_jsonb`, `min/max value`, `states[]`, `categories[]`, `channel`, `last_notified_at`.
- `tenant_tender_imports` or add to `tenders`: `public_tender_id` FK (nullable) + `UNIQUE (tenant_id, public_tender_id)` so import is idempotent and corrigenda can propagate to imported copies.
- Indexes: GIN on `search_tsv`, HNSW on `embedding`, btree `(status, bid_submission_end)`, `(state, category)`, trigram on `title`/`authority`.

Ingestion job:
- Not in request path; not `asyncio.create_task`. Celery beat / Render cron / GitHub Action → per-source adapter (`sources/gem.py`, `sources/cppp.py`, …) implementing `list_since(cursor)` → `fetch_detail(id)` → normalized DTO. Note CPPP/GePNIC use CAPTCHA + session-bound listings and their ToS restricts scraping; GeM has bid listings at bidplus with pagination. An aggregator/data-licensing API (or official RSS/"Latest Tenders" feeds where available) is far more reliable than scraping; budget for legal review.
- Upsert `ON CONFLICT (source, source_tender_id) DO UPDATE ... WHERE content_hash <> EXCLUDED.content_hash`; record change → corrigendum row → notify subscribed/imported tenants.
- Lazy document fetch: only download NIT/BOQ PDFs when a tenant imports or opens it (cost control); reuse `parsed_artifacts` SHA cache so N tenants importing the same tender parse once.
- Politeness: rate limiting per host, retries with backoff, robots/ToS compliance, rotating not required if using API.
- Close-out job marking `status=closed` after `bid_submission_end`.
- Render free plan constraints: no always-on worker, sleeping web dyno, ephemeral disk → needs external cron + R2 storage + managed Redis or Postgres-based queue (e.g. `SKIP LOCKED` job table).

Search:
- Postgres FTS (`tsvector` with `simple`+`english` configs; Hindi titles exist) + pg_trgm for fuzzy authority/title + pgvector embeddings for semantic "similar to my past projects" matching. Meilisearch/Typesense only if facet volume demands.
- Eligibility pre-qualification (existing `procurement_math`) computed per tenant at query time on top-N results, or materialized nightly into `tenant_tender_matches (tenant_id, public_tender_id, score, qualifies, reasons_jsonb)`.

Endpoints:
- `GET /api/discovery/tenders?q=&state=&category=&source=&min_value=&max_value=&closing_after=&closing_before=&qualified_only=&cursor=&limit=` (keyset pagination on `(bid_submission_end, id)`).
- `GET /api/discovery/tenders/{id}` (detail + docs + corrigenda).
- `POST /api/discovery/tenders/{id}/import` (idempotent; creates tenant `tenders` row linked by `public_tender_id`, enqueues doc fetch+ingestion, **charges credits server-side**).
- `GET/POST/DELETE /api/discovery/saved-searches`, `GET /api/discovery/matches` (personalized feed).
- Admin: `GET /api/admin/ingestion-runs`, `POST /api/admin/ingestion/{source}/run`.
- All discovery reads require auth + rate limiting (prevents competitors bulk-exporting the dataset).

---

## 8. God-file split suggestions

`company.py` (1437 lines, 16 endpoints, 5 concerns) → package `app/api/company/`:
- `vault.py` — GET/PUT `/vault` + vault DTO assembly (`:163-513`); move fact-key → field mapping to `services/company_profile.py` (shared with `compliance._compute_company_eligibility_profile`, `discovery`, `generation` which all re-parse facts ad hoc).
- `projects.py`, `certificates.py` — sub-resources (`:518-635`).
- `credits.py` — `/credits` (`:640-717`) → arguably belongs in `plans`/`billing` router.
- `facts.py` — legacy `/facts` (`:722-782`).
- `documents.py` — `/documents` CRUD (`:978-1286`) with extraction moved to `services/company_doc_extractor.py` (`_extract_company_text_from_bytes`, `_regex_extract_company_facts`, LLM prompt, normalization of crore/lakh, `_upsert_fact_from_doc`), and `/upload-old-bid` (`:785-897`) reusing that service (they duplicate logic with different verification semantics).
- `letterhead.py` — letterhead CRUD + image normalization (`:1289-1437`) → `services/letterhead.py`; store images in object storage, keep only key in DB.
- `schemas/company.py` — request models (`:97-158`), `RECOMMENDED_DOCUMENTS`, `DEFAULT_LETTERHEAD`.
- Introduce a `CompanyFactRepository` with a single `upsert(tenant_id, key, ...)` backed by `UNIQUE(tenant_id, fact_key)` + `INSERT … ON CONFLICT` (fixes N+1 and MultipleResultsFound).

`tenders.py` (678): split `upload.py` (upload + process + ingestion dispatch → `services/ingestion_dispatch.py` with one queue abstraction), `tenders.py` (CRUD), `viewer.py` (page image, SSE), move stale-recovery out of GET into a scheduled job, move cascade delete into `services/tender_lifecycle.py` (shared by delete + transfer-to-vault which duplicate `:585-596` / `:659-670`).

`compliance.py` (664): router (~120 lines) + `services/eligibility.py` (`_compute_company_eligibility_profile`, `_req_threshold_inr`, `evaluate_compliance_for_tenant` — it's already called from ingestion, so it should not live in an API module or raise `HTTPException`).

Cross-cutting: add `deps.py` with `get_owned_tender(tender_id, user, db)` dependency → removes ~15 copy-pasted ownership queries and makes T1/T2/T3-type bugs impossible; `deps.require_credits(op, cost)` for server-side metering.

---

## 9. Ratings (1-10)

- **API design: 4/10.** Consistent `/api/<area>/{tender_id}/<action>` naming and Pydantic bodies in places, but: no response models on most routes (ad-hoc dicts), no pagination, side effects in GET (`tenders.py:216`), RPC-style verbs, dead/advertised-but-missing routes (`rag /stream`, discovery), business logic and `HTTPException` inside reusable functions, duplicated cascade-delete and fact-upsert code, god-files.
- **Tenancy isolation: 5/10.** Most routes correctly filter by `tenant_id`, but three real cross-tenant read paths (T1 unauth `get_tender`, T2 page images, T3 precedence graph), unauth SSE, public `/storage` mount under local backend, no RLS backstop, global parse cache.
- **Authz: 2/10.** JWT-claims-only auth, anonymous tokens accepted everywhere, `/auth/anonymous` unthrottled, no role enforcement, no suspension enforcement, credit gating client-side only, racy RAG debit, JWT signing key reused as admin setup key in URL, third-party admin emails in defaults, Google token audience not checked.
- **Input validation: 3/10.** Extension-only checks, full in-memory reads before size checks, unlimited file counts, no string length limits on Pydantic models (→ DB errors leaked as 500), unvalidated `doc_type`/`category`/`position`-style enums, unescaped HTML in emails, xlsx formula injection, arbitrary data-URLs stored, LLM output parsed with bare `float()`.

## Top fixes (ordered)
1. Reject `is_anonymous` in `get_current_user` (separate `get_any_user` for trial flows); rate-limit `/auth/anonymous`.
2. Server-side credit metering dependency with atomic `UPDATE … WHERE credit_balance >= n RETURNING` for every LLM/ingestion route; fix `rag.py:47-90`.
3. Fix T1 (`tenders.py:299-302` require user), T2 (`tenders.py:428` add tenant filter + require user, `private` cache), T3 (pass tenant to `StatutoryClauseGraphEngine` and filter), T4 (SSE auth via short-lived signed token query param).
4. Remove `detail=str(exc)` in `main.py:121`; replace `/api/admin/setup-db` key with a separate secret in a header using `hmac.compare_digest` (or delete endpoint).
5. Use R2 (not local) in prod and drop the `/storage` static mount; serve files via authorized, short-TTL presigned URLs.
6. Newsletter: Turnstile + rate limit + double opt-in token + HTML-escape template vars + signed unsubscribe.
7. Trial: real client IP from trusted proxy hop, CAPTCHA, global daily budget, parse in thread.
8. Enforce `Tenant.is_active` and roles via dependencies; validate Google `aud`; prune `admin_emails` default.
9. Stream uploads with size cap (`request.stream()` / `SpooledTemporaryFile` + early abort), cap file count, magic-byte sniff, per-tenant quota.
10. Move PyMuPDF/Pillow/openpyxl/numpy to `asyncio.to_thread` or worker; replace `asyncio.create_task` ingestion with durable queue; remove re-ingestion side effect from `GET /api/tenders`.
