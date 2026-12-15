# BidBharo (ex-BidKaro) Backend Audit

Scope: `backend/` as of HEAD `e24c70e`. Read-only review. Paths are relative to `backend/` unless prefixed with `../`.
Method: full read of core, auth, plans, admin, llm_router, email (OTP), models and infra. Two parallel sub-audits covered the services/workers and the remaining API modules. The highest-severity claims from the sub-audits were re-verified by hand: `tenders.py:299-302`, `tenders.py:428-440`, `advanced_ai.py:156-166`, `rag.py:47-77`.
No secret values were read or printed. Only the variable *names* in `.env` were listed.

---

## 0. Executive summary

The codebase looks big: about 15k LoC in `app/`, 13 routers, "10/10" doc names. The real core is much thinner: PDF to text, LLM JSON extraction, pgvector RAG, and a deterministic eligibility calculator. Around that core sit services that fabricate output when an LLM fails.

**Security is the blocker.** Several independent paths allow full account takeover or free credits:
- forged JWTs (config-name mismatch)
- unverified-email admin
- the `/auth/migrate` tender theft
- the unsigned Razorpay webhook
- `dev_otp` echo
- Google token audience not checked

**Reliability on Render free is poor:**
- in-process `asyncio.create_task` jobs
- ephemeral local storage served publicly
- no Redis or worker
- `create_all` instead of migrations

### 0.1 Deployment-config reality (root cause of several P0s)

`../render.yaml` sets `ENVIRONMENT=production` and `SECRET_KEY` (generated). `app/core/config.py` reads different names: `app_env` (env `APP_ENV`) and `app_secret_key` (env `APP_SECRET_KEY`), via pydantic-settings with no aliases.

Unless the Render dashboard sets `APP_ENV` and `APP_SECRET_KEY` by hand (please verify), production runs with:
- `app_env="development"` (`config.py:21`). Every `is_prod` guard is off: demo checkout, unsigned webhooks.
- `app_secret_key="bidkaro-dev-secret-key-32-chars-long-minimum!"` (`config.py:22`). That string is in git. It is the **JWT HS256 signing key** (`core/security.py:65,71`) **and** the `/api/admin/setup-db` key (`main.py:253`).

Anyone can therefore mint a token with any `tenant_id` and `role="admin"`.

`render.yaml` also omits:
- `REDIS_URL`, so the default `localhost` is used and the in-memory fallbacks apply
- `STORAGE_BACKEND`, so `local` is used (ephemeral disk, public `/storage` mount)
- `OPENROUTER_API_KEY` / `GEMINI_API_KEY`, so OCR is off and the router degrades to Groq or a stub
- `RAZORPAY_WEBHOOK_SECRET`
- `GOOGLE_CLIENT_ID`
- `ADMIN_EMAILS`

---

## 1. Ratings

| Area | Score | One-line reason |
|---|---|---|
| Architecture & layering | 3 | God-files (company.py 1437, ingestion.py 1147); service imports API layer (`ingestion.py:1104` → `api.compliance`); two dispatch paths (Celery vs create_task) diverge; feature theater |
| Data model & migrations | 3 | Alembic migration is a 0-byte file; schema = `create_all` at boot; FTS column never populated; child `tenant_id` not FK; no unique keys for upserts |
| Tenancy isolation | 4 | Most queries scoped, but 3 cross-tenant read paths + `/auth/migrate` cross-tenant *write/theft* + public `/storage` |
| AuthN | 2 | Forgeable JWT (default key), Google `aud` unchecked + auto-link by email, `dev_otp` echo, unverified-email admin, no revocation, anonymous tokens = full accounts |
| AuthZ / admin | 2 | Roles decorative, suspension unenforced, admin via hardcoded email list incl. third-party domains, setup-db keyed on JWT secret in query string |
| Payments & credits | 3 | Razorpay signature/idempotency done properly on happy path; but webhook unsigned when secret unset, demo mode live when `APP_ENV` wrong, server-side metering absent on all expensive endpoints, RAG debit race |
| Input validation / uploads | 3 | Size checked after full read, ext-only type check, no file count cap, zip/xlsx bomb, XLSX formula injection, unescaped HTML in emails |
| Reliability (Render free) | 2 | Fire-and-forget tasks lost on sleep/redeploy, recovery triggered by GET and re-runs live jobs → duplicates, ephemeral disk, sync Redis on loop |
| LLM layer | 4 | Real multi-provider cascade with 429 handling; but silent stub responses on total failure, no schema validation, no cost persistence per tenant, no caching, no budget, prompt injection unguarded, outdated model IDs |
| Pipeline (ingest → compile) | 3 | Works for clean digital NITs; classifier rejects real/scanned NITs; 280-chunk truncation; corrigendum flow dead; fabricated fallbacks |
| RAG | 3 | Effectively pgvector + FlashRank; FTS/trigram/cross-ref legs dead; corrigendum chunks hidden; citations unverified |
| Feature-theater honesty | 2 | swarm_review returns "BID READY / 88" on LLM failure; voice_briefing has no voice; visual detector has no CV and is unwired |
| Observability | 2 | structlog never configured; request-id bound but never cleared and client-controllable; no metrics, no error tracking, LLM cost not persisted |
| Performance | 4 | Sync fitz/openpyxl/numpy/docx on loop in many handlers; N+1 in compliance/company upserts; no pagination; heavy JSONB loaded everywhere |
| Tests | 3 | 90 collected; `-x` run: **31 passed, 1 failed** (stopped). Hits live local Postgres, no conftest/isolation; zero tests for IDOR, webhook signature, credit races; some tests assert vulnerable behaviour |
| **Overall** | **3** | Demo-grade. Not safe to take real payments or real customer tender data until P0s are fixed |

---

## 2. Pipeline as implemented (stage by stage)

On Render as configured: no Redis, local storage, likely no OpenRouter/Gemini key.

1. **Upload**: `api/tenders.py:34` `upload_tender`.
   - Auth is *optional*.
   - Anonymous callers get a random `tenant_id` with no Tenant row (`:50-57`), so the FK fails and the SQL is leaked in the 500.
   - Extension allow-list includes `.zip` and `.xls`; neither is supported downstream.
   - The 50 MB check runs after the full `await file.read()` (`:81-83`).
   - No file-count cap. Storage key is sanitised (`services/storage.py:105-109`).
2. **Dispatch**: `redis_events.is_redis_available()` does a sync ping (`redis_events.py:27-38`).
   - Redis up: Celery `apply_async`.
   - Otherwise: bare `asyncio.create_task(run_direct_ingestion)` (`tenders.py:168`). No reference kept, no semaphore. This is the production path.
3. **Hash/cache**: `ingestion.py:181`. sha256 runs on the loop.
   - Global `ParsedArtifact` cache across tenants.
   - It caches LLM *and regex-fallback/stub* facts permanently (`:922-942`, `on_conflict_do_nothing`).
4. **Extract**: PyMuPDF in `to_thread` (`:255`, good).
   - DOCX: paragraphs only, tables dropped (`:477-482`).
   - XLSX → BOQ: fixed columns, not read-only (`:486-521`).
5. **Classify**: regex only (`document_classifier.py`), run *before* OCR (`ingestion.py:273`).
   - Scanned NITs become `invalid_empty`.
   - Real NITs get misclassified:
     - "driving licence" → ID (`document_classifier.py:47,130`)
     - `"pan" in filename` matches "company" (`:115`)
     - GST + Udyam → statutory (`:142`)
6. **Lexical sieve**: `lexical_sieve.py:143-150`. The keyword regex has no `\b`, so `pan`, `nit`, `cin` and `gem` match inside ordinary words.
7. **OCR**: not OCR, a multimodal LLM per page (`ingestion.py:525-563`).
   - Skipped without OpenRouter/Gemini keys.
   - When enabled: `fitz` render on the event loop and no page cap.
   - OCR'd pages are never selected for extraction, because the sieve already ran.
8. **Fact/requirement extraction**: `ingestion.py:609-800`.
   - Raw NIT text goes into the prompt (up to 128k chars). No delimiting.
   - JSON repair is heuristic. No schema or type validation, so type drift crashes ingestion (`:981`, `:989`).
   - `normalize_tender_value_to_inr` treats anything below 50,000 as crores (`:93-107`).
   - When the LLM fails, the **regex fallback invents requirements with fake clause refs** (`:776-798`).
9. **Chunk/embed**: `ingestion.py:804-880`.
   - 400-word windows. `MAX_CHUNKS=280` silently drops the rest (about 100-140 pages).
   - `clause_ref`/`section_path` are never set.
   - Embedding failure gives NULL vectors.
   - **Corrigendum chunks are inserted with `is_superseded=True`** (`:852`), so RAG hides them.
10. **RAG**: `rag_hybrid.py`.
    - Designed as RRF of FTS + pgvector + trigram + cross-ref, then FlashRank rerank, then LLM.
    - In practice only the vector leg works:
      - `search_vector` is never populated: no trigger, empty migration.
      - `clause_ref` is NULL.
    - Citations equal the retrieved chunks. No answer-to-source verification.
    - Tenant filter is correct (`:261,275,289,323`).
11. **Eligibility/compliance**: `api/compliance.py:323 evaluate_compliance_for_tenant`. Deterministic via `procurement_math`.
    - Auto-run only on the in-process path (`ingestion.py:1101-1111`), not Celery.
    - Similar-work check uses a hardcoded 3/2/1 rule on estimated value, not the extracted threshold (`compliance.py:385-386`).
    - MSME EMD logic contradicts the audit's EMD logic (`procurement_math.py:280-283` vs `:478-485`).
12. **BOQ**: `api/boq.py`. Export via openpyxl, with a **formula injection** from tender text (`boq.py:128-137`).
    - BOQ ingest never finalises Tender status, so stale-recovery re-ingests it forever and duplicates items (`ingestion.py:259-269`).
13. **Corrigendum**: **dead**. No code creates `CorrigendumChange` rows. `/apply` iterates an empty table and matches on the NULL `clause_ref` (`api/corrigendum.py:52-104`).
14. **Generation/bid compiler**: `api/generation.py:39` runs inline in the request.
    - Deterministic forms plus LLM methodology/QC plus a two-layer audit. Celery task `workers/tasks_generation.py` is `pass`.
    - Forms pre-fill **false declarations**:
      - Form C: "LD NIL", "Outstanding"
      - Form D: every machine "Owned"
      - Form E: "NIL" commitments
    - The audit reads `qc_plan` while the key is `qc_and_hse_plan`, so the QC plan is never audited.
    - `audit_cover1_commercial_leak` nearly always raises a false CRITICAL.
15. **Payments/credits**: `api/plans.py`. Razorpay order, verify and webhook. Ledger in `credit_ledger_and_ai_runs` with unique `idempotency_key`. Debits come only from the client-called `/plans/consume` and from `rag.py`.
16. **Admin**: `api/admin.py`. Metrics, tenants CRM, credits, plans, settings, logs.
    - Metrics contain invented numbers.
    - `SystemSetting` values are editable but read nowhere else.

**Restart behaviour:**
- Render free sleeps after about 15 minutes idle and redeploys. All in-flight `create_task` work is lost, and so are locally stored uploads.
- "Recovery" is a side effect of `GET /api/tenders` (`tenders.py:216-257`). It re-dispatches any tender in `processing|pending` older than 3 minutes, **including jobs still running**.
- Inserts are non-idempotent, so this duplicates chunks, requirements and BOQ items, and doubles LLM spend.

---

## 3. Findings by area

### 3.1 Security: authentication

| # | Sev | file:line | Defect | Fix |
|---|---|---|---|---|
| A1 | P0 | `../render.yaml:11-20` vs `core/config.py:21-22` | Env names mismatch (`ENVIRONMENT`/`SECRET_KEY` vs `APP_ENV`/`APP_SECRET_KEY`), so prod likely uses the public default JWT key and `development` mode | Rename in render.yaml. Make `app_secret_key` required with no default, and fail startup if it is the default or `app_env != production` on Render. Rotate the key; this invalidates all tokens |
| A2 | P0 | `core/security.py:174-262` | Google verification never checks `aud`/`azp` == `GOOGLE_CLIENT_ID`, and accepts *access tokens* from any OAuth client | Use `google.oauth2.id_token.verify_oauth2_token(token, Request(), CLIENT_ID)`. ID tokens only. Require `email_verified` |
| A3 | P0 | `api/auth.py:359-369` | Google login looks up by `google_id OR email` and **auto-links** an existing password/OTP account. The email compare is case-sensitive, unlike the rest of the code. `email_verified` is ignored | Link only when `email_verified` and the audience is valid. Prefer an explicit link flow from a logged-in session |
| A4 | P0 | `services/email_service.py:384-385`, `api/auth.py:481,781` | When `BREVO_API_KEY` is empty, `/otp/send` and `/forgot-password` **return the OTP in the response** (`dev_otp`). Anyone can then log in as, or reset the password of, any email | Only when `app_env=="development"` and an explicit `DEV_OTP_ECHO=1`. Otherwise fail closed |
| A5 | P0 | `api/auth.py:133-242` + `core/security.py:148-156` + `config.py:129` | `/register` issues a token without verifying email. `require_admin_user` grants admin to any user whose email is in `admin_emails`. The default list includes `admin@bidkaro.com` and **third-party domains** (`director@shivalikinfra.in`, `director@larsen-infra.in`). Anyone who registers one of those addresses becomes platform admin | Remove the email-based admin path. Use a DB `role` set only by migration/CLI, and require verified email. Empty default `admin_emails` |
| A6 | P1 | `core/security.py:89-107` | `get_current_user` trusts claims only: no DB lookup, no `is_anonymous` rejection (the docstring says it rejects), no `Tenant.is_active` check, 24 h tokens, no revocation. Password reset does not invalidate sessions (`auth.py:815`) | Add `token_version` on User (bump on reset or role change) and check it with a cached lookup. Reject anonymous tokens except on trial routes. Shorter access tokens plus refresh |
| A7 | P1 | `api/auth.py:612-642` | `/auth/anonymous` has no rate limit and creates Tenant+User `role=owner`. Combined with A6 and missing metering, this means unlimited free LLM use and DB growth | Rate-limit, Turnstile, and do not mint full JWTs for anonymous users |
| A8 | P1 | `core/rate_limiter.py:33-36`, `main.py:153-156`, `api/trial.py:27-35` | Client IP = **first** `X-Forwarded-For` value, which the client controls. All rate limits and trial fingerprints are bypassable | Use uvicorn `--proxy-headers --forwarded-allow-ips` with Render's hop, or take the last untrusted hop |
| A9 | P2 | `api/auth.py:143-151,262-305` | Account enumeration: `register` 409 says `suggested_method`; login distinguishes no-account / wrong-password / google / otp | Generic errors |
| A10 | P2 | `api/auth.py:461-482` | OTP resend resets the attempt counter (`email_service.py:68`). With XFF spoofing, guessing is unbounded and floods the victim with email | Per-email send cooldown and a daily cap, counted independently of IP |
| A11 | P2 | `../backend/scripts/seed_demo.py:61-63` | Seeds `rajesh@apexinfra.in` / `password123` with `role="admin"` | Never run against prod. Guard with an env check |

### 3.2 Security: authorization, tenancy, IDOR

| # | Sev | file:line | Defect / exploit | Fix |
|---|---|---|---|---|
| Z1 | **P0** | `api/auth.py:676-728` `/auth/migrate` | `guest_tender_id`: if the owning tenant has `plan_tier=="free"`, which covers most real customers, **all** of that tenant's tenders, documents, requirements and CompanyFacts are re-assigned to the caller. Any logged-in user who knows one tender UUID steals the victim's whole workspace | Only allow migration from tenants whose users are *all* `is_anonymous`, matched by `anon_session_id` bound to a signed token the caller holds. Drop `guest_tender_id` |
| Z2 | P1 | `api/tenders.py:299-302` | `get_tender` adds the tenant filter only `if user`. No token or an invalid token gives an unscoped read of requirements, compliance and generated-doc keys | Require `get_current_user`. Add a shared `get_owned_tender` dependency |
| Z3 | P1 | `api/tenders.py:428-440` | Page-image endpoint never filters by tenant, and sends `Cache-Control: public, max-age=86400` (`:489`) | Ownership check, `private, no-store` |
| Z4 | P1 | `api/advanced_ai.py:156-166` + `services/clause_graph.py:65-73` | Precedence graph queries by `tender_id` only, which leaks another tenant's clause snippets | Pass `tenant_id`, verify ownership |
| Z5 | P1 | `main.py:236-243` | `/storage` is a public `StaticFiles` mount of all uploads and generated bids. Vercel also proxies `/storage` (`../vercel.json:11-13`) | R2 with short-TTL presigned URLs. Remove the mount |
| Z6 | P2 | `api/tenders.py:500-522` | SSE `/status` has no auth: progress and error leak, plus long-lived connection DoS | Signed short-lived token |
| Z7 | P1 | `api/admin.py:436-472` | Tenant suspension writes `is_active` but nothing reads it, so it is cosmetic | Enforce in the auth dependency |
| Z8 | P2 | `core/security.py:125` | `require_role` is unused. owner/member/viewer roles are decorative | Apply to mutating routes |
| Z9 | P2 | `api/corrigendum.py:79-95` | UPDATE by id without a tenant predicate (defence in depth) | Add predicates; consider Postgres RLS on `tenant_id` |
| Z10 | P2 | `models/models.py:178,214,260,286,314,366,399,438,465,498,643,669` | Child `tenant_id` columns are not FKs to `tenants`. No composite FK guaranteeing `child.tenant_id == tender.tenant_id`. Tenant delete orphans CompanyFact, CompanyDocument, ledger, PaymentOrder, AuditLog, KnowledgeChunk rows are cascade-only via tender | Add FKs with `ON DELETE CASCADE`. Also write a DPDP-grade tenant-erasure job that deletes blobs too (`tenders.py:571-597` leaves blobs) |

### 3.3 Security: admin, secrets, errors, CORS, uploads

- **P0** `main.py:251-265` `POST /api/admin/setup-db?key=`:
  - Compares the query param with the **JWT signing key**, using non-constant-time `!=`.
  - The key travels in URLs and logs.
  - With A1 the key is public, so anyone can run `CREATE EXTENSION` plus `create_all`.
  - Fix: delete it, and run `alembic upgrade head` in a Render pre-deploy command.
- **P1** `main.py:116-123`: the global handler returns `"detail": str(exc)` for every unhandled exception. That leaks SQL statements and parameters (the test log shows a full `SELECT company_documents...`), paths and internals.
  - Other leaks: `advanced_ai.py:63,66`, `company.py:1380`, `security.py:268`, `auth.py:474` (Brevo error text).
  - Fix: return the request id only.
- **P1** `../backend/Dockerfile:23` `COPY . .` with **no `.dockerignore`**:
  - A local `docker build` bakes `.env` into the image. `.env` holds all API keys plus `VERCEL_TOKEN` and `RENDER_API_KEY`.
  - It also copies `.venv/` and `uploads/`.
  - Render builds from git, where `.env` is gitignored, so Render is fine. Fix: add `.dockerignore`.
- **P2** `main.py:200-217`: `allow_origin_regex=r"https://.*\.vercel\.app"` with `allow_credentials=True` trusts every Vercel site. Low risk today (Bearer header) but a trap if cookies are adopted. Pin your project's preview pattern.
- **P2** `main.py:94`: `x-request-id` is taken from the client unvalidated (log injection). `bind_contextvars` is never cleared.
- **Uploads**:
  - No magic-byte sniffing, no file-count cap, no per-tenant quota.
  - Size is checked after a full read: `tenders.py:81`, `company.py` 25 MB, `trial.py` 20 MB.
  - xlsx/docx zip-bomb exposure (`ingestion.py:479,495`, openpyxl not `read_only`).
  - The letterhead upload stores raw bytes with the client MIME when Pillow fails (`company.py:1400-1404`).
  - `PUT /letterhead` accepts unbounded data-URLs stored in CompanyFact JSONB, which every vault/compliance query then loads.
- **Prompt injection**: raw tender text and user chat go into prompts with only `json.loads` on output.
  - Locations: `ingestion.py:621`, `rag_hybrid.py:437-442`, `mock_committee.py:55-74`, `bid_compiler.py:364-371`.
  - LLM-extracted facts from uploaded company docs are stored as `verified` (`company.py:1137,1151,1228`), so a crafted PDF can set the turnover that drives compliance verdicts.
  - Fix: delimit untrusted text, validate output with a schema, check that `exact_snippet` is a substring of the source, and mark LLM facts `unverified`.
- **Email HTML injection**: `email_service.py:928-934` interpolates `name`/`company` from public `/newsletter/subscribe` unescaped. That turns our sender into a phishing relay.
  - `/newsletter/subscribe` has no rate limit or double opt-in.
  - `/unsubscribe` is unauthenticated.
- **SSRF**: none found. There are no user-supplied URLs. The Google token is passed as a query param to Google only.

### 3.4 Payments and credit ledger

What works:
- `verify-payment` locks the `PaymentOrder` and `Tenant` rows `FOR UPDATE` (`plans.py:708-721`).
- It checks the HMAC with `compare_digest` (`:752-765`) and binds the order to the tenant (`:717`).
- It cross-checks amount and status via the Razorpay API (`:770-787`).
- Idempotency is keyed `rzp-{payment_id}` with a unique constraint (`models.py:506`).
- The webhook uses the same key. A verify/webhook race is stopped by the unique index.

Defects:
- **P0** `plans.py:998-1012` **webhook signature is skipped when `RAZORPAY_WEBHOOK_SECRET` is empty and `app_env != production`**, which is the likely prod state (A1, and render.yaml lacks the variable).
  - The `notes` branch (`:1064-1077`) credits **any `tenant_id` named in the payload** without a PaymentOrder.
  - So anyone can `POST /api/plans/razorpay/webhook` with `{"event":"payment.captured","payload":{"payment":{"entity":{"id":"x1","notes":{"tenant_id":"<me>","plan_id":"pro"}}}}}` and get 1500 credits, repeatably with new ids.
  - Fix: always require the secret. Remove the notes branch; credit only via an existing PaymentOrder whose `amount` and `order_id` match.
- **P0 (conditional on A1)** `plans.py:634-639,788-790`: demo checkout is active whenever `app_env != production`, which gives free packs via `order_demo_*`. Demo grants are also counted as revenue in admin metrics.
- **P1** server-side metering is absent:
  - Ingestion, `/generation/compile`, `/generation/audit`, swarm, mock-committee and company doc OCR never check or debit credits.
  - Debits happen only when the frontend calls `/plans/consume` (`plans.py:268`), and that call does not check that `tender_id` belongs to the tenant (`:285-293`).
  - Fix: a `require_credits(op)` dependency that atomically reserves with `UPDATE tenants SET credit_balance=credit_balance-:n WHERE id=:t AND credit_balance>=:n RETURNING ...`, refunds on failure and is idempotent per (tenant, tender, stage).
- **P1** `rag.py:47-77`: the balance is read unlocked, then a multi-second LLM call runs, then `tenant.credit_balance = max(0, balance-1)` writes an **absolute value**. This allows N-1 free queries and *overwrites concurrent top-ups* (lost update). Fix: the same atomic decrement, reserved before the LLM call.
- **P2** `plans.py:292-297`: idempotency is SELECT-then-INSERT, so the second request gets an IntegrityError 500. Catch it and return `already_unlocked`.
- **P2** `plans.py:784-787`: amount/status verification fails open on `RequestError` or non-200. It also does not require `status=="captured"`. Signature verification alone is acceptable per Razorpay; documenting this is enough.
- **P2** `plans.py:1119-1120`: the webhook swallows all exceptions and returns 200, so Razorpay never retries. Return 5xx on transient DB errors.
- **P2**: credit `expires_at` is written but never enforced. `credit_balance` is one counter with no expiry burn-down. `/trigger-expiry-check` only sends email.
- **P2** `plans.py:819`: `plan_tier` is overwritten on every purchase, including a downgrade from pro to single.

### 3.5 Reliability (Render free, 512 MB)

- **P0 for data**: storage is local, the disk is ephemeral, so uploads and generated bids vanish on every deploy or sleep. Fix: `STORAGE_BACKEND=r2`.
- **P1**: background work runs as untracked `asyncio.create_task` (`tenders.py:168,231,550`, `main.py:51`).
  - Tasks are lost on restart. The event loop holds only weak references, so tasks can be garbage-collected.
  - No concurrency cap, so several 50 MB PDFs mean OOM and restart.
  - Fix: a Postgres job table claimed with `SELECT ... FOR UPDATE SKIP LOCKED`, worked by an in-process worker with `Semaphore(1)` and a heartbeat. Or a paid worker with managed Redis. Make ingestion idempotent: delete-before-insert per `doc_id`, `UNIQUE(doc_id, chunk_index)`.
- **P1**: recovery inside `GET /api/tenders` (`tenders.py:216-257`) re-runs live jobs every 3 minutes. Move it to the job queue with a lease and a heartbeat.
- **P1**: BOQ, zip and unsupported uploads never reach a terminal status (`ingestion.py:259-269`), so they loop forever.
- **P1** Celery path (`workers/tasks_ingestion.py:73,98-111`):
  - `asyncio.run` per task reuses an engine bound to the previous loop.
  - The release-credit unique-key conflict rolls back the FAILED status.
  - The path diverges from the direct path: no auto-compliance.
- **P2**: sync Redis ping/publish without socket timeout on the event loop (`redis_events.py:27-44,87-92`). A new pool is created per call (leak). `_memory_status` grows unbounded.
- **Memory**:
  - fastembed bge-small ONNX resident, about 150-250 MB.
  - FlashRank is downloaded at runtime after every cold start; it is not pre-cached in the Dockerfile.
  - Lazy loads have no lock (`embeddings.py:29`, `reranker.py:32`).
  - Full page IR is stored per artifact in JSONB.
  - `services/__init__.py` imports everything eagerly.
  - Fix: pre-cache the reranker in the Dockerfile or disable it on free tier. Consider remote embeddings to free about 200 MB.
- **Cold start**: the Docker image includes gcc/g++ build tools (`Dockerfile:10-12`). Use a multi-stage build.
  - `create_all` runs on every boot (`main.py:56-65`), *before* the `vector` extension exists on a fresh DB. The failure is swallowed as a warning.
- **Timeouts**: LLM clients use a 120 s timeout. With up to 5 attempts and a 5-6 provider cascade, one call can take many minutes.
  - Ingestion holds one DB transaction and connection for the whole OCR and LLM run (`ingestion.py:1088-1122`).
  - Gemini SDK calls in `to_thread` have no timeout (`llm_router.py:770,805`).
- **`../docker-compose.prod.yml`**:
  - Redis uses `allkeys-lru` while also serving as the Celery broker and OTP store, so it can evict queued tasks. Use `noeviction`.
  - `--workers 4` with in-memory fallbacks (OTP, rate limits, trial) gives inconsistent state.

### 3.6 LLM layer (`services/llm_router.py`)

- **Real**: 4 tiers with a provider cascade (Ollama, OpenRouter, Groq, Gemini, Ollama) and 429 handling with `retry-after` (`:690-721`). Groq `max_tokens` is clamped. The httpx clients are shared.
- **P1** `:556`, `_stub_response` (`:822-832`): when every provider fails, the router **returns a success** whose content is "[BidKaro AI Stub ...]".
  - Callers parse it, cache it (ParsedArtifact) or show it, and the user may already have been charged.
  - Fix: raise `LLMUnavailable`, map it to 503, and never cache it.
- **P1** no structured-output validation anywhere. `response_format=json_object` is dropped on the Gemini path (`:748-794`).
  - Fix: Pydantic models per prompt, one repair retry, then fail.
- **P1** cost accounting:
  - `complete()` accepts `tenant_id`/`operation_type` (`:159-161`) but ignores them. Cost is only logged.
  - It is persisted only for RAG (`rag.py:85`). swarm hardcodes `total_cost_inr=5.50` (`swarm_review.py:440`). Gemini tokens are estimated as `len/4` (`:778`).
  - Admin "unit economics" are invented (`admin.py:166-171`).
  - Fix: write an `llm_calls` row per call (tenant, op, model, tokens, cost, latency), and enforce a per-tenant daily budget.
- **P2**: config-vs-code drift.
  - Tier-3 cost settings say DeepSeek (`config.py:97-98`) while the default model is `anthropic/claude-3.5-sonnet` (`config.py:62`).
  - Hardcoded per-model prices are at `:424-447`.
  - Model IDs are likely deprecated or retired (`gemini-2.0-flash-001`, `claude-3.5-sonnet`, `gemini-1.5-pro`, `llama-3.1-8b-instant`). Verify they are still served.
  - `openrouter_model_audit` is unused.
- **P2**: no response caching (except the sha256 parse cache), no prompt caching, no per-request token budget beyond `max_tokens`.
  - `genai.configure` is called on every request (global state).
  - Ollama fallback on Render hits localhost, a wasted attempt on every failure.
- **Hallucination guards**: none. RAG "grounded citation verification" (`rag_hybrid.py:15`) is not implemented. Extraction snippets are not checked against the source, and the regex fallback fabricates them.
- **Eval harness**: none. The `tests/run_*_10_out_of_10_*` scripts are journey or stress scripts, not evals. Build a golden set of 20-30 real NITs with expected EMD, turnover, similar-work, closing date and BOQ counts, and track extraction precision and recall per model.

### 3.7 Observability

- `structlog.configure` is never called (grep finds none), so output uses the dev console renderer, not JSON.
- `bind_contextvars(request_id=...)` runs (`main.py:98`) but is never cleared, and the id is client-supplied.
- No metrics (Prometheus or OTel), no Sentry, no LLM call table, no job table.
- The health check (`main.py:246-248`) does not touch the DB.
- Two rate limiters exist (the middleware at `main.py:139-195` and the dependency in `core/rate_limiter.py`). The middleware opens a new Redis connection per request. The in-memory dict never evicts keys.
- Fix:
  - JSON structlog with `merge_contextvars`, cleared per request.
  - Sentry SDK.
  - `/api/health/ready` that checks the DB.
  - `llm_calls` and `jobs` tables surfaced in admin.

### 3.8 Performance

- Sync CPU or IO on the event loop (single uvicorn worker, so the whole API stalls):
  - fitz render: `tenders.py:450-484`, `company.py:799-801,911-912,1373-1376`, `ingestion.py:537-546`
  - pdfplumber twice per page: `trial.py:309-334`
  - Pillow: `company.py:1385-1399`
  - openpyxl: `boq.py:80-165`, `ingestion.py:497-517`
  - DOCX compile: `generation.py:181`
  - numpy Monte Carlo, up to 50k×25×26: `advanced_ai.py:95`
  - local file IO: `storage.py:39-53`
- N+1:
  - `compliance.py:516-522` (one SELECT per requirement, and no unique key, so duplicates)
  - `company.py:404-431,1118` (about 25 round trips per vault PUT)
  - `corrigendum.py:76-96`
  - `tenders.py:220-229`: per-tender doc query, plus a full blob read just to test existence
- Over-fetching: `CompanyDocument.extracted_text` (20k chars) and letterhead base64 are loaded on every vault or compliance call. Use `load_only`/`defer`.
- No pagination on most list endpoints.
- RAG vector CTE uses `ROW_NUMBER() OVER (ORDER BY embedding <=> ...)` with tenant/tender filters. HNSW is likely bypassed, which is fine at current scale. Add a partial index or iterative scan later.
- `admin.py:117-135` pulls all purchase rows into Python to sum them.

### 3.9 Data model and migrations

- `alembic/versions/0001_initial_schema.py` is **0 bytes**. The schema comes from `Base.metadata.create_all` at boot (`main.py:62`) and from `/setup-db`.
  - New columns are never added to existing tables.
  - The local test DB already drifted: the failing test reports `relation "company_documents" does not exist`.
  - Fix: autogenerate a baseline, `alembic stamp` existing prods, run `alembic upgrade head` as Render pre-deploy, and delete `create_all` from lifespan.
- `knowledge_chunks.search_vector` comment says it is "Populated via trigger" (`models.py:324`), but there is no trigger. Use `GENERATED ALWAYS AS (to_tsvector('simple', content)) STORED`.
- Missing uniques:
  - `company_facts (tenant_id, fact_key)`, which causes the `MultipleResultsFound` 500s
  - `compliance_results (tender_id, requirement_id)`
  - `knowledge_chunks (doc_id, chunk_index)`
  - `tenders (tenant_id, reference_no)` for imports
- Naive `datetime.utcnow()` everywhere (`models.py:41`), while admin uses tz-aware `datetime.now(timezone.utc)` (`admin.py:88`). Mixed naive and aware comparisons risk errors. Standardise on `timestamptz`.
- `Vector(384)` is hardcoded (`models.py:327`) while `embedding_dim` is configurable (`config.py:84`).
- `Tender` has no `category` column, so `bid_compiler.py:666` always uses "works".

### 3.10 Architecture, layering, dead code

- God-files:
  - `api/company.py` (1437 lines, 16 endpoints, 5 concerns)
  - `services/ingestion.py` (1147)
  - `api/plans.py` (1125)
  - `services/email_service.py` (971, with inline HTML templates)
  - `api/auth.py` (935)
- Suggested split is in §8 of the sub-audit, summarised:
  - `api/company/{vault,projects,certificates,documents,letterhead}.py`
  - `services/company_profile.py`
  - `services/eligibility.py` (move `evaluate_compliance_for_tenant` out of the API layer)
  - `deps.get_owned_tender`
  - `deps.require_credits`
- Layer violations:
  - The service imports the API (`ingestion.py:1104`).
  - `HTTPException` is raised inside reusable functions.
  - `api/__init__.py` exports a stale subset of routers.
- Dead or stub code:
  - `workers/tasks_generation.py` (pass)
  - Celery in prod (no worker)
  - `visual_drawing_detector.py` (unwired)
  - `api/discovery.py` (unmounted dummy)
  - `procurement_math.check_joint_venture_qualification` and `calculate_corrigendum_impact` (tests only)
  - corrigendum apply
  - FTS, trigram and cross-ref RAG legs
  - `SystemSetting`, read only by admin
  - RAG `/stream`, advertised in a docstring but not implemented
  - unused deps: `jinja2`, `tenacity`, `orjson`
- Bug: `tenders.py:461,466` uses `re` without importing it, so every highlighted page image returns a 500.

### 3.11 Feature theater

| Service | Real? | Wired | Tested | Verdict |
|---|---|---|---|---|
| `monte_carlo_ptw` | numpy MC on invented priors: N(0.14, 0.035) i.i.d. (`:71-75`). Fallback invents 12% rebate / 75% win (`:125-128`). "CPWD 17.5" ALB citation hardcoded | `POST /api/advanced/{id}/monte-carlo-ptw` | shape only | Real code, fake inputs. Label as illustrative or feed historical L1 data |
| `mock_committee` | One LLM prompt, fictional persona "Er. V. K. Sharma", canned fallback asserting facts not in evidence (`:115`) | `POST .../mock-committee` | passes on fallback | Theater |
| `swarm_review` | 4+1 LLM calls; **every lens falls back to PASS with fabricated "verified" text; arbiter fallback = "BID READY", 88** (`:171,229,292,351,422-423`) | `POST .../swarm-review` | API smoke | **Dangerous.** It tells a bidder they are compliant when nothing ran. Fail closed |
| `voice_briefing` | f-string template, no audio; always says affidavits "are prepared" (`:69`); defaults 25 Cr turnover / 50 Cr value | `GET .../voice-briefing` | yes | Theater |
| `visual_drawing_detector` | Counts `get_drawings()` / `get_images()`; vision flag ignored; returns invented specs ("IS:456", "Structural Steel") (`:103-120`) | **unwired** | yes | Stub. Delete |
| `clause_graph` | Substring keyword match; fake "Supreme Court precedence" citation (`:125`); **IDOR** | `GET .../precedence-graph` | smoke | Theater + vulnerability |
| `procurement_math` | Real deterministic formulas; some invented thresholds and contradictions (MSME EMD) | compliance, bid_compiler | `test_procurement_math.py` | Mostly real. Fix contradictions, make rates configurable |
| `lexical_sieve` | Real regex scorer; no `\b` | ingestion | yes | Real, sloppy |
| admin metrics | `active_pipeline_val_cr` falls back to 12480 (`admin.py:152`), margin 96.5 (`:171`), MRR = revenue×1.15 (`:177`), LLM cost = tenders×₹3.40 | `/api/admin/metrics` | — | Fabricated KPIs |

### 3.12 Tests

- Run: `python -m pytest -x -q` (Python 3.14.4, local venv) gave **31 passed, 1 failed** in 82.7 s, stopped at the first failure. 90 tests collected.
- The failure: `tests/test_company_vault.py::test_company_vault_crud_and_compliance_linkage` returns 500 because `relation "company_documents" does not exist`. This is local DB schema drift (no migrations) and it also shows the SQL leak in the 500 body.
- There is no `conftest.py`. Tests share the dev Postgres with no transaction rollback or isolation, and the rate limiter is disabled under pytest (`rate_limiter.py:59`).
- `test_discovery.py` targets the now-unmounted router and will fail.
- `test_google_sso_e2e.py::test_google_sso_links_existing_email_account` *asserts* the auto-link behaviour from A3.
- Missing tests:
  - cross-tenant access (every `/{tender_id}` route with another tenant's token)
  - `/auth/migrate`
  - webhook signature and forged notes
  - concurrent consume/RAG debits
  - anonymous-token rejection
  - setup-db
  - upload limits
  - LLM-down behaviour (must fail, not PASS)
- Recommended:
  - pytest fixtures with a throwaway Postgres (testcontainers or `pgvector/pgvector:pg16`) migrated by Alembic
  - a parametrised IDOR suite over the OpenAPI route list
  - a golden-NIT extraction eval

---

## 4. Tender discovery / listing: current state and integration design

**Current state**:
- `api/discovery.py` (unmounted since `e24c70e`) served 6 hardcoded fake tenders (`BENCHMARK_DISCOVERY_TENDERS`, `:42-146`). Dates are computed at import time.
- "Import" created a tenant `Tender` with `readiness_score=78` (hardcoded), plus fabricated requirements, BOQ and compliance rows (`:369-508`). No documents or chunks were created.
- `Tender` (`models.py:129-167`) is a **tenant-owned workspace copy**: title, reference_no, authority, closing_at, values, status, summary_jsonb.
- It has no source, external_id, url, state, category or published_at fields. There are no tables for public listings.

**Design for a real feed** (GeM BidPlus, CPPP eprocure.gov.in, state GePNIC/NIC portals, IREPS, or a licensed aggregator API):
- **Global tables (not tenant-scoped)**:
  - `public_tenders`:
    - `source`, `source_tender_id`, `reference_no`, `title`, `organisation_chain`, `authority`, `state`, `district`, `category`
    - `tender_type`, `estimated_value_inr`, `emd_inr`, `tender_fee_inr`
    - `published_at`, `bid_submission_end`, `bid_opening_at`, `prebid_at`, `status`
    - `source_url`, `raw_jsonb`, `content_hash`, `first_seen_at`, `last_seen_at`
    - `search_tsv` (generated), `embedding vector(384)`
    - `UNIQUE(source, source_tender_id)`; cross-source dedupe on normalised `(reference_no, authority, closing_date)` into a `canonical_id`
  - `public_tender_documents`: url, sha256 linking to the existing `parsed_artifacts`, kind.
  - `public_tender_corrigenda`
  - `ingestion_runs`: per-source cursor and stats.
  - `tenant_saved_searches` / `alert_subscriptions`
  - `tenders.public_tender_id` FK with `UNIQUE(tenant_id, public_tender_id)`, for idempotent import and corrigendum propagation.
- **Indexes**:
  - GIN(search_tsv)
  - trigram(title, authority)
  - btree(status, bid_submission_end)
  - btree(state, category)
  - HNSW(embedding)
- **Ingestion**:
  - Per-source adapters `list_since(cursor) -> fetch_detail -> DTO`.
  - Upsert with `ON CONFLICT (source, source_tender_id) DO UPDATE ... WHERE content_hash <> EXCLUDED.content_hash`. A detected change creates a corrigendum row and notifies subscribers.
  - Fetch documents lazily, only on import or open, and reuse the sha256 parse cache across tenants.
  - Run on an external cron (Render cron job, GitHub Action or Celery beat), never in the request path.
  - CPPP and GePNIC use CAPTCHA and restrictive terms; prefer an aggregator or data licence and get legal review.
- **Endpoints**:
  - `GET /api/discovery/tenders?q&state&category&source&min_value&max_value&closing_before&qualified_only&cursor` with keyset pagination on `(bid_submission_end, id)`
  - `GET /api/discovery/tenders/{id}`
  - `POST /api/discovery/tenders/{id}/import`: idempotent, enqueues the document fetch and ingestion, debits credits server-side
  - saved searches
  - a matches feed using `procurement_math` pre-qualification, materialised nightly into `tenant_tender_matches`
  - admin ingestion-run views
  - Require auth and rate-limit reads to prevent bulk scraping.
- **Render free constraints**: no always-on worker and an ephemeral disk. A real feed therefore needs an external cron, R2 storage, and a Postgres-backed job queue or managed Redis.

---

## 5. Prioritised fix list

### P0: before any real user or payment
1. Fix env names in `render.yaml` (`APP_ENV`, `APP_SECRET_KEY`).
   - Make the secret mandatory, and refuse to boot with the default key or non-production mode on Render.
   - Rotate the key.
   - Also add `RAZORPAY_WEBHOOK_SECRET`, `GOOGLE_CLIENT_ID`, `STORAGE_BACKEND=r2` and the R2 vars, `REDIS_URL` (or remove the Redis dependence), `OPENROUTER_API_KEY` and `ADMIN_EMAILS=`.
2. Razorpay webhook (`plans.py:998-1077`):
   - Always verify the signature.
   - Remove the `notes` branch and credit only through a matching `PaymentOrder`.
   - Disable demo checkout unless `app_env=="development"`.
3. Delete `/api/admin/setup-db` (`main.py:251-265`) and move to Alembic. Generate a real baseline migration.
4. `/auth/migrate` (`auth.py:676-728`): restrict to anonymous-only source tenants proven by a signed session. Drop `guest_tender_id`.
5. Admin model: remove email-list admin (`security.py:148-156`, `config.py:129`) and require verified email.
6. Google SSO: verify `aud` with `google-auth`, accept ID tokens only, require `email_verified`, and stop auto-linking (`security.py:174-269`, `auth.py:359-369`).
7. Stop echoing `dev_otp` outside explicit dev mode (`email_service.py:384`).
8. IDOR: require auth plus tenant on `get_tender` (`tenders.py:299`), page image (`:428`) and precedence-graph (`advanced_ai.py:164`). Remove the public `/storage` mount (`main.py:236`).

### P1: next 2-3 weeks
9. Server-side credit metering dependency with an atomic `UPDATE ... WHERE credit_balance >= n`. Fix the RAG lost update (`rag.py:47-77`).
10. Reject anonymous tokens in `get_current_user`. Rate-limit `/auth/anonymous`. Enforce `Tenant.is_active`. Add `token_version` revocation.
11. Remove `detail=str(exc)` (`main.py:121`) and the other leaks. Add `.dockerignore`.
12. Durable job queue (Postgres `SKIP LOCKED`) with a concurrency cap of 1 on free tier.
    - Idempotent ingestion: delete-before-insert, unique `(doc_id, chunk_index)`.
    - Terminal status for BOQ and unsupported files.
    - Remove recovery from `GET /api/tenders`.
13. LLM router: raise on total failure instead of a stub, and never cache fallbacks.
    - Pydantic-validated outputs.
    - Persist `llm_calls` per tenant with a budget.
    - Update model IDs.
14. Fail closed in `swarm_review`, `mock_committee`, `voice_briefing` and the bid compiler.
    - No fabricated PASS or "verified" text.
    - Form C/D/E placeholders become `[[ACTION REQUIRED]]`.
    - Fix the `qc_plan` key.
15. Real client IP behind the proxy. Turnstile plus a global budget on `/trial/analyze`, `/newsletter/subscribe` and `/auth/anonymous`. HTML-escape email template variables. Signed unsubscribe links.
16. Upload hardening: streamed size cap, file-count cap, magic bytes, `read_only` openpyxl, page caps, PyMuPDF and Pillow work in `to_thread` or a worker. Fix the XLSX formula injection (`boq.py:128-137`).
17. RAG fixes:
    - generated `search_vector` column
    - populate `clause_ref`
    - corrigendum chunks not superseded
    - remove the 280-chunk cap, or make it page-aware and logged
18. Classifier: run OCR before classification. Add word boundaries. Make NIT signals win over incidental ID/statutory keywords.

### P2: hardening and quality
19. Configure structlog JSON output and clear contextvars. Add Sentry, a DB readiness probe, and metrics.
20. Add FKs on child `tenant_id` with cascade, uniques for upserts, `timestamptz`, and a tenant-erasure job that also deletes blobs.
21. Split the god-files. Add `get_owned_tender` and `require_credits` dependencies. Move eligibility into services. Delete `visual_drawing_detector`, `discovery.py`, the Celery stub and unused deps.
22. Batch N+1 queries. Add `load_only` for heavy columns, pagination, and `asyncio.to_thread` for remaining sync CPU work.
23. Tests: conftest with an isolated migrated DB, an IDOR matrix, webhook/credit race tests, LLM-down tests, and a golden-NIT extraction eval.
24. Fix the contradictions in `procurement_math` (MSME EMD), configurable inflation, the `< 50,000 → crores` heuristic, and the unescaped `ilike` in corrigendum. Replace invented admin KPIs with real aggregates.
25. Build the public tender feed per §4.
