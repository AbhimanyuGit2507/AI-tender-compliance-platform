# Backend changes: audit remediation (Dec 2026)

Branch `ui-ux-rework`. Scope: `backend/`, `render.yaml` and `.env.production.example`. Nothing is committed or deployed.

**Second pass (paywall, sessions, jobs, Alembic):** see §1.7–§1.11 for the contract changes and §2.1 for deploy steps.

## 1. API contract for the frontend

### 1.1 Tender item shape

`GET /api/tenders` returns an array of these items. `GET /api/tenders/{id}` and `PATCH /api/tenders/{id}` return the same fields.

```jsonc
{
  "id": "uuid", "title": "str", "authority": "str|null", "reference_no": "str|null",
  "closing_at": "iso|null", "estimated_value_inr": 0.0, "emd_inr": 0.0, "pbg_percent": 0.0,
  "contract_period_years": 0.0, "evaluation_type": "str|null", "readiness_score": 0 /* null until eligibility is paid */,
  "status": "pending|processing|ready|error|invalid_document|trial",
  "summary": { /* object|null; see the keys below */ },
  "requirements_count": 0, "created_at": "iso",
  "bid_stage": "new|reviewing|preparing|submitted|won|lost|dropped",
  "bid_stage_updated_at": "iso|null", "submitted_at": "iso|null",
  "notes": "str|null",
  "outcome": {"rank": "L1", "our_quote_inr": 0.0, "winning_quote_inr": 0.0, "remarks": "str"} /* or null */,
  "unlocked_stages": ["read", "eligibility", "bid_file"]   // the subset that is paid for this tender
}
```

`GET /api/tenders/{id}` also returns:
- `page_count`
- `documents[]`, each with `id, filename, category, status, processing_error, is_corrigendum, page_count, created_at`
- `requirements[]`
- `generated_documents[]`, each with `download_url = /api/generation/{tid}/download/{doc_id}`. This replaces `docx_storage_key`. **Always `[]` until `bid_file` is in `unlocked_stages`.**
- `compliance_results[]`. **Always `[]` until `eligibility` is in `unlocked_stages`.**

**Eligibility redaction** (list, detail and PATCH responses): while `eligibility` is not in `unlocked_stages`,
`readiness_score` is `null` and these summary keys are removed: `eligibility_verdict`, `disqualification_reasons`,
`credit_guard_active`, `profile_completeness_pct`.

Summary keys the frontend can rely on:
- `summary.error`: user-facing error text when `status == "error"`.
- `summary.credits_refunded`: an int. It is set whenever a tender fails and its `read` charge is refunded, including for an invalid primary document. It is `0` when the daily free pass paid for the read; the pass itself is re-opened. It is missing if no failure has happened.
- `summary.extraction_failed`: true when AI extraction failed. In that case no requirements were extracted.
- `summary.source == "guest_trial"`: carried-over guest tenders. They also have `summary.key_requirements` and `summary.key_risks`.

### 1.2 Bid pipeline: `PATCH /api/tenders/{tender_id}`

- Auth: a registered (non-anonymous) user, tenant-scoped. Another tenant's tender returns 404.
- Request body (every field is optional; only the fields you send change):

  ```json
  {"bid_stage": "new|reviewing|preparing|submitted|won|lost|dropped",
   "notes": "≤20000 chars, null clears",
   "title": "1..512 chars",
   "outcome": {"rank": "≤16 chars", "our_quote_inr": ">=0", "winning_quote_inr": ">=0", "remarks": "≤2000"} | null}
  ```

- Behaviour:
  - Changing `bid_stage` sets `bid_stage_updated_at`.
  - The first move to `submitted` sets `submitted_at`.
  - An invalid stage returns **422**.
- Response: the tender item (§1.1).

### 1.3 Credits (decided by the server)

Product stages and costs:

| Product stage | Ledger stage | Credits | Charged by |
|---|---|---|---|
| `read` | `stage1_screening` | 15 | `POST /api/tenders/upload`, `POST /api/discovery/{irn}/import`, `POST /api/tenders/{id}/process` |
| `eligibility` | `stage2_eligibility` | 25 | `POST /api/compliance/{tender_id}/check` (the only place eligibility runs) |
| `bid_file` | `stage3_compile` | 60 | `POST /api/generation/{tender_id}/compile`; includes the final check `POST /api/generation/{tender_id}/audit` |
| `question` | `rag_query` | 1 | `POST /api/rag/{tender_id}/query` |

Rules:
- **One-time per tender.** `read`, `eligibility` and `bid_file` are charged once per tender. Calling again returns the same result without a charge. The idempotency key is `debit:{tenant}:{tender}:{stage}`, the legacy format, so old `/plans/consume` debits count.
- **Daily free pass.** The first `read` per tenant per IST day is free.
- **`question`.** Charged on every call. It is reserved atomically **before** the LLM runs, and refunded if the AI fails.
- **Automatic refunds** happen when:
  - ingestion of the primary document ends in error, zero text or zero chunks;
  - the primary document is classified as "not a tender";
  - a tender is stuck in `pending|processing` for more than 15 minutes;
  - a discovery import downloads no documents, or its import job fails every attempt;
  - an ingestion job fails its last attempt (§2.1);
  - eligibility or compile fails, including when the AI is unavailable.

  A refund re-locks the stage. A refund of a daily-pass read re-opens the pass.

**402 detail shape.** Every metered endpoint, and `/plans/consume`, returns this:

```json
{"detail": {"code": "insufficient_credits",
            "message": "Not enough credits for eligibility: 25 required, 10 available. Please recharge.",
            "required": 25, "available": 10, "stage": "stage2_eligibility"}}
```

`stage` is the ledger stage key. Map it back to the product stage with the table above.

**503 when the AI is unavailable.** RAG, compile and trial return this; no credits are kept:

```json
{"detail": {"code": "ai_unavailable", "message": "The AI service is temporarily unavailable. No credits were charged. ..."}}
```

`GET /api/plans/credits` returns the existing fields plus two new ones:

```json
{"tenant_id": "...", "plan_tier": "...", "available_credits": 0, "total_ai_spend_inr": 0.0,
 "costs": {"read": 15, "eligibility": 25, "bid_file": 60, "question": 1},
 "daily_free_available": true}
```

Metered responses carry extra fields:
- Upload and discovery import add `credits_charged`, `daily_pass_used` and `available_credits`.
- `/process` adds `credits_charged`.
- RAG keeps `credits_deducted` and `available_credits`.

`POST /api/plans/consume` still works for backward compatibility and goes through the same helper. Its response shape is unchanged. It now checks that `tender_id` belongs to the caller, and returns 404 otherwise. The new frontend should not call it.

### 1.4 Upload and attach

- **`POST /api/tenders/upload`**
  - Requires a registered user. Anonymous tokens and requests without a token get **401**. Guests use `/api/trial/*`.
  - Accepts `.pdf .docx .xlsx .xls`. `.zip` was removed because it was never supported downstream.
  - Every file is validated before anything is charged.
  - One upload is one tender and one `read` charge.
- **`POST /api/tenders/{tender_id}/documents`** (new)
  - Request: multipart `files` (a list), plus an optional form field `category` (`boq` or `corrigendum`). Without `category`, the filename heuristic is used: corrigendum/addendum, boq/bill, nit, `.xls(x)` means boq, anything else is tender.
  - Uses the same validation and the 50 MB limit as upload. Accepts `.xls`.
  - Checks ownership (404 otherwise).
  - **No credits are charged.**
  - Ingests only the new documents.
  - For corrigenda, change detection runs and fills `GET /api/corrigendum/{tender_id}`.
  - Response **202**: `{"tender_id", "documents": [{"doc_id", "filename", "category"}], "status": "processing"}`.
- **Progress:** poll `GET /api/tenders/{id}`, which shows `status` and per-document `status` / `processing_error`.

### 1.5 Guest trial carry-over

**`POST /api/trial/analyze`** returns the existing fields plus:
- `tender_id`: the UUID of the guest Tender the server created. It has status `trial`, and its NIT is stored but not ingested.
- `anon_session_id`: a 48-hex secret that binds the tender to this guest. Treat it like a token: keep it only in `localStorage` (`bidkaro_guest_tender`) and never put it in a URL.

The trial no longer invents defaults. An unusable AI answer returns 503 `ai_unavailable`.

**`POST /api/auth/migrate`** (registered user) takes this body:

```json
{"guest_tender_id": "uuid (optional)", "anon_session_id": "secret (required)"}
```

- `anon_session_id` is required, and must belong to an anonymous user.
- With `guest_tender_id`, only the guest tenant that owns that tender is migrated, and only if that tender belongs to a tenant of that session.
- A source tenant must contain only anonymous users.
- A bare `guest_tender_id` (the old behaviour) gets `{"success": false}`.
- Migration moves tenders, documents, requirements, company facts, knowledge chunks, BOQ items, compliance results and generated docs.
- After migration, `POST /api/tenders/{id}/process` runs the full analysis, which charges `read`.

`POST /api/auth/anonymous` now also returns `anon_session_id`.

### 1.6 Auth on file and stream routes

- `GET /api/tenders/{id}`, `GET /api/tenders/{id}/pages/{n}/image` and `GET /api/tenders/{id}/status` (SSE):
  - accept the **Authorization: Bearer header only**;
  - check tenant ownership.
- Query-string tokens (`?token=`) are **not** accepted, because they leak into access logs and Referer headers.
- Page images are sent with `Cache-Control: private, no-store`.
- Browsers should poll `GET /api/tenders/{id}` instead of using EventSource.
- The public `/storage` mount is gone. DOCX downloads go through the authenticated `GET /api/generation/{tid}/download/{doc_id}`.

### 1.7 Paywall: paid results need the paid stage (402 `stage_locked`)

Eligibility no longer runs after ingestion. It runs only in `POST /api/compliance/{id}/check`, after the
`eligibility` charge. (If `eligibility` is already paid, a newly ingested document re-runs it for free.)

| Endpoint | Needs stage |
|---|---|
| `GET /api/compliance/{id}`, `GET /api/compliance/{id}/pre-bid-queries` | `eligibility` |
| `GET /api/generation/{id}/documents`, `GET /api/generation/{id}/download/{doc_id}`, `POST /api/generation/{id}/audit` | `bid_file` |

When the stage is not paid (another tenant's tender is still 404):

```json
{"detail": {"code": "stage_locked", "stage": "eligibility", "message": "Check eligibility to see this.", "required": 25}}
{"detail": {"code": "stage_locked", "stage": "bid_file", "message": "Make the bid file to see this.", "required": 60}}
```

`stage` is the **product** stage here (unlike `insufficient_credits`, whose `stage` is the ledger key).
`required` is the stage cost. To unlock, call the charging endpoint (`/compliance/{id}/check` or `/generation/{id}/compile`).
The final check (`/audit`) is free and repeatable once `bid_file` is paid. Discovery pre-qualification on
`/api/discovery/feed` stays free (a CPWD-norm estimate).

### 1.8 Sessions: logout, revocation, suspension

- Tokens carry `tv` = `users.token_version`. `get_current_user` checks it against the DB on every request.
- **`POST /api/auth/logout`** (any signed-in user, Bearer token) → `200 {"success": true, "message": "Signed out on all devices."}`. It increments `token_version`, so **every** token of that user (all devices) stops working.
- `POST /api/auth/reset-password` also increments it.
- Revoked token, deleted user, or a token whose tenant no longer matches → **401**
  `{"detail": {"code": "session_expired", "message": "Your session has ended. Please sign in again."}}`.
  Clear the stored token and send the user to sign-in.
- Suspended tenant (`tenants.is_active = false`) → **403**
  `{"detail": {"code": "account_suspended", "message": "This account is suspended. Contact support."}}`.
- Plain `401 "Not authenticated"` / `"Invalid or expired token"` (string detail) are unchanged.
- Tokens issued before this change have no `tv`; they count as `tv = 0` and stay valid until logout or expiry.

### 1.9 Company documents: free, capped per day (429 `daily_limit`)

`POST /api/company/documents` and `POST /api/company/upload-old-bid` cost no credits. Each call counts as one
read; a tenant gets `COMPANY_DOC_READS_PER_DAY` (default 30) per IST day. Over the cap:

```json
{"detail": {"code": "daily_limit", "message": "You can add up to 30 documents a day. Try again tomorrow."}}
```

Each read writes a ledger row (`operation_type = "company_doc_read"`, `credits_delta = 0`) so AI cost per tenant
is visible. The slot is taken before the AI runs (a failed read still counts). Concurrent uploads cannot exceed the cap.

### 1.10 Experimental AI is switched off (410 `feature_unavailable`)

Every `/api/advanced/*` route returns **410** `{"detail": {"code": "feature_unavailable", "message": "This feature is not available."}}`
and runs nothing, unless `ENABLE_EXPERIMENTAL_AI=true` (default `false`). Gated:

| Route | Service | Why |
|---|---|---|
| `POST /api/advanced/{id}/swarm-review` | `swarm_review` | LLM "specialist board" role-play scored as an audit |
| `POST /api/advanced/{id}/monte-carlo-ptw` | `monte_carlo_ptw` | win probability from assumed discount distributions, no award data |
| `POST /api/advanced/{id}/mock-committee` | `mock_committee` | LLM role-play of an evaluation committee |
| `GET /api/advanced/{id}/voice-briefing` | `voice_briefing` | scripted briefing from caller-supplied numbers |
| `GET /api/advanced/{id}/precedence-graph` | `clause_graph` | heuristic clause precedence presented as a statutory rule |

`visual_drawing_detector` has no route (only tests use it), so nothing to gate. The frontend should hide these features.

### 1.11 Error codes (summary)

| Status | `detail.code` | When |
|---|---|---|
| 402 | `insufficient_credits` | a charge needs more credits (§1.3) |
| 402 | `stage_locked` | a paid stage's results before that stage is paid (§1.7) |
| 429 | `daily_limit` | company-document reads over the daily cap (§1.9) |
| 401 | `session_expired` | logged out elsewhere, password reset, user deleted (§1.8) |
| 403 | `account_suspended` | tenant suspended by an admin (§1.8) |
| 410 | `feature_unavailable` | experimental AI routes (§1.10) |
| 503 | `ai_unavailable` | AI provider down; nothing charged (§1.3) |

Upload/attach/process responses: `documents[].task_id` is now the durable job id (or a Celery task id).

## 2. Changes by area

### Schema (now Alembic; see §2.1)
- Production runs `alembic upgrade head` at startup (`app/core/migrations.py`). Dev/tests keep `create_all` + schema patches.
- Alembic lives in `backend/alembic` (async env, asyncpg, URL from `DATABASE_URL`). Revisions:
  - `0001_baseline`: the models plus the columns/indexes `schema_patches` adds (`ix_tenders_tenant_stage`, `ix_ledger_tenant_tender` are now declared on the models too).
  - `0002_jobs_token_version`: `jobs` table and `users.token_version` (idempotent `IF NOT EXISTS`).
  - The old empty `0001_initial_schema.py` was deleted.
- Original stop-gap, still used for dev/tests and to adopt a pre-Alembic DB: `app/core/schema_patches.py`:
  - `apply_schema_patches(conn)` runs idempotent `ADD COLUMN IF NOT EXISTS` / `CREATE INDEX IF NOT EXISTS`.
  - `ensure_extensions(engine)` creates `vector`, `pg_trgm` and `uuid-ossp`.
- Both run in the `main.py` lifespan after `create_all`, and in `tests/conftest.py`.
- New columns:
  - `tenders.bid_stage` (default `'new'`), `bid_stage_updated_at`, `notes`, `submitted_at`, `outcome_jsonb`
  - `users.email_verified` (default false; no backfill)
- New indexes: `ix_tenders_tenant_stage`, `ix_ledger_tenant_tender`.
- The `POST /api/admin/setup-db` endpoint was deleted.

### Credits (`app/services/credits.py`, new)

The module provides `charge`, `refund`, `unlocked_stages`, `daily_free_available`, `STAGE_CREDIT_COSTS` and `PRODUCT_COSTS`.

How a charge works:
- The debit is an atomic `UPDATE tenants SET credit_balance = credit_balance - :cost WHERE id=:id AND credit_balance >= :cost RETURNING credit_balance`.
- The ledger insert runs inside a SAVEPOINT. If a concurrent duplicate hits the unique idempotency key, the debit rolls back and the call returns as idempotent.

How a refund works:
- The debit row is re-keyed to `refunded:{id}`, which re-opens the stage.
- A `refund:{id}` row is inserted, so each debit can be refunded only once.
- The balance is incremented atomically.

The racy RAG read-modify-write was replaced. The Celery ingestion task now reuses `run_direct_ingestion`; its fake `+25 RELEASE` ledger row (which never touched the balance) is gone.

### Security
1. **`/auth/migrate`**: requires the guest secret. A source tenant must have only anonymous users; `plan_tier == "free"` and `name == "Anonymous"` are no longer checked.
2. **Admin**: granted by the DB role `admin`/`superadmin`, or by an email in `ADMIN_EMAILS` that is also verified (`email_verified`, set by OTP verify and verified Google login). The JWT role claim is no longer trusted. The default `admin_emails` is `biddingplatformai@gmail.com`.
3. **Google SSO**: verification uses tokeninfo (`id_token=` or `access_token=`). It requires `aud`/`azp` == `GOOGLE_CLIENT_ID` when that is configured, and requires `email_verified`. Email lookup is case-insensitive. An account is linked only on a verified email; a different existing `google_id` returns 409. Error text no longer echoes exceptions.
4. **Tenant scoping**:
   - `GET /tenders/{id}` requires auth.
   - Page image and SSE require the header and check ownership.
   - The precedence graph checks ownership, and `clause_graph` filters by `tenant_id`.
   - The voice-briefing corrigenda query is tenant-filtered.
   - The public `/storage` mount was removed.
5. **Razorpay webhook**: always requires a valid signature; returns 503 if `RAZORPAY_WEBHOOK_SECRET` is empty. The `notes` branch was removed. Credits are granted only via an existing `payment_orders` row with a matching amount. Calls are idempotent via `rzp-{payment_id}` and `order.status == "paid"`.
6. **`dev_otp`**: returned only when `APP_ENV == "development"`. The Brevo error text is no longer echoed.
7. **Global 500 handler**: returns `{"detail": "Internal server error", "request_id": ...}`. A client-supplied `x-request-id` is used only if it matches `[A-Za-z0-9._-]{8,64}`. The swarm-review 500 no longer leaks the exception.
8. **`backend/.dockerignore`**: excludes `.env*`, `.venv`, `uploads`, `__pycache__`, `tests`, `.fastembed_cache`.
9. **`render.yaml`**: `ENVIRONMENT` became `APP_ENV`, and `SECRET_KEY` became `APP_SECRET_KEY`. Settings refuse to start when `APP_ENV=production` and the secret is the default.
10. **Client IP**: taken from the right-most `X-Forwarded-For` hop (`TRUSTED_PROXY_HOPS`, default 1), else `request.client.host`. Used by the rate limiter, auth middleware, trial fingerprint and audit log.
11. **Uploads and process**: `/tenders/upload`, `/tenders/{id}/process`, `/tenders/{id}/documents`, `PATCH` and discovery import require a non-anonymous user. This also removes the random-`tenant_id` foreign-key leak.
12. **Sessions** (§1.8): `users.token_version` + JWT `tv`, `POST /api/auth/logout`, password reset revokes tokens, suspended tenants get 403. `get_current_user` now reads the user/tenant row on every request.
13. **Experimental AI** (§1.10): `/api/advanced/*` return 410 unless `ENABLE_EXPERIMENTAL_AI=true`.

### Ingestion
- **Real-format detection.** `sniff_format` reads magic bytes (`%PDF`, `PK\x03\x04` checked by zip member, `\xD0\xCF\x11\xE0`). BIFF `.xls` files are read with **xlrd 2.0.2** (pure Python; added to `requirements.txt` and installed in `.venv`). xlsx is read with openpyxl `read_only=True`. This fixes `File is not a zip file` for `BOQ_2317177.xls`.
- **No readable text.** Under 50 characters of text, or zero chunks, raises a user error: "No readable text — this looks like a scanned PDF. Upload a text PDF or enable OCR." For the primary document, the doc and tender become `error`, `read` is refunded, and `summary.credits_refunded` is set.
- **Primary document** means the earliest `nit|tender|technical|financial` document, or else the earliest document. A failed non-primary document only marks that document as errored.
- **Classifier scope.** The "is this a tender?" classifier runs only for primary categories, so a BOQ or corrigendum can no longer mark the whole tender invalid.
- **Status changes.** Ingestion no longer moves a finished tender back to `processing`. A primary BOQ-only upload now finalises as `ready`.
- **Groq default model.** The default `model_fast_text` is now `llama-3.3-70b-versatile` (already the `model_reasoning` default). The local `.env` overrides it with a qwen model.
- **Background work is a durable job** (§2.1). No `asyncio.create_task` remains for ingestion or discovery import.
- **Stale recovery.** It no longer re-dispatches jobs. A tender in `processing|pending` for more than 15 minutes **with no queued/running job** becomes `error` with "Processing was interrupted. Re-upload the document.", and `read` is refunded.
- **No free eligibility.** `run_direct_ingestion` no longer calls `evaluate_compliance_for_tenant`; it re-runs it only when `eligibility` is already paid.
- **fastembed cache.** The Dockerfile sets `ENV FASTEMBED_CACHE_PATH=/app/.fastembed_cache` before the pre-cache step. `embeddings.py` passes `cache_dir` from that variable.
- **Corrigendum chunks** are no longer inserted with `is_superseded=True`, so they stay searchable. Superseding original clauses is still done by `/corrigendum/{id}/apply`.
- **Corrigendum detection** (new `services/corrigendum_detector.py`):
  - It runs after a corrigendum is ingested.
  - The LLM lists changes. A change is kept only if at least 60% of its `updated_text` words appear in the corrigendum.
  - Re-running replaces that document's rows.
  - If the AI fails, the document stays `done` and gets a `processing_error` note.

### Honesty and feature theater
- **`llm_router`**: when every provider fails it raises `LLMUnavailableError` instead of returning stub text.
  - RAG and compile map it to 503 `ai_unavailable` and refund.
  - Ingestion marks the doc errored and refunds `read`.
  - Bid-compiler layer-B audit now adds a "semantic audit could not run" warning instead of passing silently.
- **`swarm_review`**: a failed lens returns `status: "UNAVAILABLE"`. If all lenses fail, or arbitration fails, the result is `status: "unavailable"`, `verdict: "UNAVAILABLE"`, `overall_score: null`. The fake cost (₹5.50) and latency are gone.
- **`bid_compiler`**:
  - Form C: LD, rating and arbitration are now `[[ACTION REQUIRED: Fill in …]]`.
  - Form D: quantity, owned/leased and condition are placeholders.
  - Form E: with no commitments it shows a placeholder, not NIL / ₹0.
  - The audit reads `qc_and_hse_plan` (it read `qc_plan` before).
  - Placeholders keep the existing `[[ACTION REQUIRED: …]]` syntax, so the audit and `custom_fields` substitution still work.
- **`admin /metrics`**:
  - Revenue counts only paid, non-demo `payment_orders`. MRR is paid revenue over the last 30 days.
  - Credits minted and burned come from the ledger.
  - LLM cost and tokens come from recorded ledger rows.
  - Unknown values are 0. The invented ₹12,480 Cr, 96.5% margin and ₹3.40 per tender are gone.
- **Ingestion regex fallback**: no longer invents requirements or fake clause refs. On AI failure it sets `extraction_failed`, stores no requirements, and does not cache the artifact.

### Tests
- New `tests/conftest.py`: creates the schema and applies patches once per session, and gives each test a fresh LLM router (cached httpx clients bound to closed loops caused `Event loop is closed`).
- New `tests/test_credits_metering.py` (9 tests):
  - atomic debit and per-tender idempotency
  - structured 402
  - concurrent charges never overdraw
  - refund happens once and re-locks the stage
  - daily pass, and its re-opening on refund
  - `/plans/credits` costs
  - RAG 402 before any AI call
  - upload requires a registered user
  - scanned PDF leads to `error` with a 15-credit refund
- New `tests/test_tenant_isolation.py` (6 tests):
  - user B cannot GET, PATCH, DELETE, fetch page images, open SSE or attach docs on A's tender
  - `?token=` is rejected
  - migrate cannot steal tenders
  - PATCH bid pipeline
  - attaching a BOQ is free and ingests only the new document
  - attaching a corrigendum detects only grounded changes
  - the guest trial tender can be claimed only with its secret
- Updated tests:
  - The Google mocks include `aud`.
  - Company-vault balances were raised to 100 (eligibility and compile are now metered).
  - The e2e pipeline uses a deterministic fake LLM (it used to depend on live Groq quota) and a 200-credit balance.

## 3. Deliberately not done

- **Alembic drift on old databases.** Adoption stamps the baseline without rewriting existing tables. `alembic check` on the local dev DB still lists cosmetic legacy drift that `create_all` never fixed (missing `ix_credit_ledger_and_ai_runs_expires_at`, unique constraints vs unique indexes on `users.google_id` / `newsletter_subscribers.email`, nullability of a few boolean/timestamp columns). Production probably has the same. Fix it in a reviewed revision after checking prod data; it does not affect behaviour.
- **Partial-ingestion cleanup on retry.** A retried ingestion attempt relies on the failed attempt's DB session rolling back; it does not delete rows a previous attempt committed.
- **Job worker memory.** Two concurrent ingestions on Render free (512 MB) may be tight; set `JOB_WORKER_CONCURRENCY=1` if the box OOMs. An OOM restart is recovered: the job is re-queued after 10 minutes, or failed and refunded when it has no attempts left.
- **Remaining audit P1/P2 items:** Turnstile or rate limits on `/auth/anonymous`, prompt delimiting and output schemas, R2 presigned URLs, `vercel.json` `/storage` proxy. `vercel.json` is outside `backend/`; its `/storage` rewrite now points at nothing.
- **Demo checkout.** Still allowed outside production. With `APP_ENV=production` in `render.yaml` it is now off in prod.
- **Operational follow-ups (not done here):**
  - Changing `render.yaml` to `APP_SECRET_KEY` with `generateValue` **rotates the JWT key on the next deploy**, so every existing session is logged out.
  - Production must set `RAZORPAY_WEBHOOK_SECRET` (webhooks return 503 without it), `GOOGLE_CLIENT_ID` and `ADMIN_EMAILS`.
  - Admins must log in once via OTP or Google so that `email_verified` becomes true.
  - **Rotate the Google OAuth client secret.** `.env.production.example` contained a real-looking `GOOGLE_CLIENT_SECRET`; it is blanked now but remains in git history.

## 4. Test result

`cd backend && .venv/bin/python -m pytest -q -p no:cacheprovider tests/`

```
121 passed, 12 warnings in 122.15s (0:02:02)
```

First pass: 106 passed (baseline before it: 86 passed, 5 failed). Second pass added 15 tests:
- `tests/test_paywall_and_caps.py` (5): eligibility results locked/redacted until paid; bid_file outputs and the free final check; ingestion never runs eligibility unless paid; company-doc cap (429 + zero-credit ledger rows); cap is race-safe.
- `tests/test_sessions.py` (3): logout revokes all devices; password reset revokes; suspended tenant 403, deleted user / forged tenant 401.
- `tests/test_jobs.py` (5): dedupe and re-queue; retries then tender `error` + refund; user errors not retried; restart recovery (re-queue vs fail + refund); worker loop recovers on startup and runs jobs.
- `tests/test_migrations.py` (2): `upgrade head` on an empty DB with no model drift; a pre-Alembic DB is stamped (data kept), upgraded and has no drift.

Updated: `test_advanced_ai` (410 by default, then enabled), `test_discovery` (import is a durable job), `test_razorpay_endpoints` (tokens need real users now), and the ingestion waits use `jobs.drain(tender_id)`. `tests/conftest.py` deletes jobs created during the test session.

## Ingestion dispatch: Celery is opt-in

Celery is used only when `USE_CELERY_WORKER=true` and Redis is reachable (set the flag only on deployments that run
`celery -A app.workers worker`). Otherwise every ingestion goes through the durable job queue (§2.1).

## 2.1 Durable jobs and Alembic: deploy notes

### Job queue (`app/services/jobs.py`)

- Table `jobs`: `id, kind, payload jsonb, status queued|running|done|failed, attempts, max_attempts (3), run_after,
  locked_at, locked_by, last_error, dedupe_key, created_at, updated_at`; unique `(kind, dedupe_key)`.
- `enqueue(db, kind, payload, dedupe_key)` inserts in the caller's transaction, so documents, the credit charge and
  the job commit together. Enqueueing while the same `(kind, dedupe_key)` is queued/running is a no-op; after it is
  done/failed the row is re-queued with a fresh attempt budget.
- Kinds: `ingest_document` (dedupe = document id; used by upload, `/documents` attach, `/process`, and each discovery
  document) and `discovery_import` (dedupe = tender id; downloads the listing's documents, then queues `ingest_document`).
- Workers: `JOB_WORKER_CONCURRENCY` (default 2) loops start in the FastAPI lifespan. They claim with
  `SELECT … FOR UPDATE SKIP LOCKED`, poll every `JOB_POLL_INTERVAL_SECONDS` (and wake on new jobs), and heartbeat
  `locked_at` every 60 s.
- Retries: a transient failure re-queues after `JOB_BACKOFF_BASE_SECONDS * 2^(attempt-1)` (30 s, 60 s). User errors
  (scanned PDF, unsupported file) are not retried. After the last attempt the tender becomes `error`,
  `summary.error` holds the user message, and `read` is refunded (existing refund logic).
- Crash recovery: on startup and every minute, `running` jobs whose `locked_at` is older than 10 minutes are
  re-queued, or failed and refunded if they had no attempts left.
- The stale-processing sweep in `GET /api/tenders` skips tenders that still have a queued/running job.

### Alembic

Startup in production (`APP_ENV=production`) runs `app/core/migrations.py` under a Postgres advisory lock:

1. **Empty DB:** `upgrade head` creates everything.
2. **Pre-Alembic DB** (has `tenants`, no known revision; this includes the current prod DB and its stale
   `alembic_version = 0001_initial_schema` row if present): missing tables are created, the idempotent
   schema patches run, the DB is **stamped once at `0001_baseline`** (no table is recreated, no data touched),
   then `upgrade head` applies `0002_jobs_token_version`.
3. **Already migrated:** `upgrade head` is a no-op.

If migration fails, the app does not start (check the Render logs). Deploy steps:

1. Take a backup (`pg_dump`) of the production DB.
2. Deploy. The first boot adopts and stamps the DB, then applies 0002. Check the log line
   `db_migrated adopted_legacy_schema=True head=0002_jobs_token_version`.
3. Later boots log `adopted_legacy_schema=False`.

Manual equivalent (from `backend/`, with `DATABASE_URL` set): `alembic stamp 0001_baseline` (only on a DB that already
has the schema and the schema-patch columns), then `alembic upgrade head`. New schema changes:
`alembic revision --autogenerate -m "..."`, review, commit. Verified locally: `upgrade head` on an empty scratch
database (`alembic check`: no drift) and adoption of the existing local DB.

New settings (in `render.yaml` and `.env.production.example`): `JOB_WORKER_CONCURRENCY=2`,
`JOB_POLL_INTERVAL_SECONDS=2`, `JOB_BACKOFF_BASE_SECONDS=30`, `ENABLE_EXPERIMENTAL_AI=false`,
`COMPANY_DOC_READS_PER_DAY=30`; `USE_CELERY_WORKER=false` is now explicit in `render.yaml`.

## Phase 2 contract: saved searches, EMD/BG ledger, notifications

All routes need `Authorization: Bearer` (`get_current_user`) and are tenant-scoped: another tenant's id
answers 404. Timestamps are UTC ISO strings ending in `Z` (`2026-12-16T02:00:00Z`); dates are `YYYY-MM-DD`.
"Days" are IST calendar days. Validation errors are 422 (FastAPI list shape unless a `detail.code` is given).

### Saved searches (`/api/alerts`)

```jsonc
// item
{ "id": "uuid", "name": "str (1-80)", "filters": { "q": "road", "state": "bihar", "category": "works",
  "closing": "7", "value": "5000000-20000000", "fit": "1", "sort": "newest" },
  "email_digest": true, "last_run_at": "iso|null", "new_count": 3 /* or null */, "created_at": "iso" }
```

- `GET /api/alerts/searches` → `[item]`, oldest first.
- `POST /api/alerts/searches` `{name, filters?, email_digest?=true}` → 201 item. 11th search for a tenant:
  422 `{detail: {code: "limit_reached", message}}`.
- `PATCH /api/alerts/searches/{id}` `{name?, filters?, email_digest?}` → item. `DELETE` → 204.
- `filters`: only the Find-page keys `q, state, category, closing, value, fit, sort` are kept (others dropped),
  stored as strings. `closing` must be 1-365; `value` is `"min-max"` in rupees, either side optional;
  `sort` one of relevance|closing|newest|value|value_asc. Mapped like `api.getDiscoveryFeed`
  (`category=all` is ignored, `fit=1` = QUALIFIED only).
- `new_count`: listings published after `last_run_at` (or `created_at` if the digest has not run yet) and not
  already emailed. One ITR call per search, cached 10 minutes per process (key includes filters and
  last_run_at). `null` when the feed is not configured or errors. If page 1 is all new and there are more
  pages, the ITR `total` is used (approximate). POST and PATCH return `new_count: null` (no ITR call).
- Daily digest (`DIGEST_HOUR_IST`, default 07:30): searches with `email_digest=true` whose user has an email,
  is not a guest and has `tender_alerts_opt_in=true`. Feed sorted newest, `status=active`, closing in the
  future, not in `seen_irns`, at most 10 per search. One email per user, subject
  `"<n> new tenders match your searches"`; each row has title, authority, state, value, closing date (IST),
  the estimated verdict and basis from `_prequalify`, and `https://bidbharo.com/find?q=<portal tender id>`
  (IRN if the portal id is missing). After a successful send: sent IRNs are appended to `seen_irns` (last 500)
  and `last_run_at` is set for every search that ran. No email when nothing is new (last_run_at still moves).
  If the send fails, the user's searches are left unchanged so the next day retries. Skipped quietly when
  `ITR_API_KEY` is not set. A search whose feed call fails is skipped for that day.

### EMD / bank guarantee ledger (`/api/instruments`)

```jsonc
// item
{ "id": "uuid", "tender_id": "uuid|null", "tender_title": "str|null",
  "kind": "emd|bg|pbg|bsd", "mode": "online|dd|bg|fdr|exempt", "amount_inr": 200000.0,
  "reference_no": "str|null", "bank": "str|null", "issued_on": "date|null", "expires_on": "date|null",
  "status": "active|refund_due|refunded|forfeited|released", "notes": "str|null",
  "created_at": "iso", "updated_at": "iso" }
```

- `GET /api/instruments?status=&tender_id=` → `[item]` sorted by `expires_on` ascending, no expiry last.
- `POST /api/instruments` (fields above minus ids/timestamps; `status` defaults to `active`) → 201 item.
  `PATCH /api/instruments/{id}` partial → item. `DELETE` → 204.
- Validation (422 `{detail: {code: "invalid_instrument", field, message}}`): `amount_inr > 0` unless
  `mode=exempt`; `expires_on >= issued_on`; `kind/mode/amount_inr/status` cannot be set to null.
  An unknown or another tenant's `tender_id` → 404.
- `GET /api/instruments/summary` →
  `{locked_inr, refund_due_inr, expiring_30d: [{id, kind, amount_inr, expires_on, tender_title}], count_active}`.
  `locked_inr` = active + refund_due; `expiring_30d` = active, expiring today..today+30 (IST), soonest first.
- Auto rule: `PATCH /api/tenders/{id}` moving `bid_stage` to `lost` or `dropped` sets that tender's
  `kind=emd, status=active` instruments to `refund_due` (same transaction).

### Notifications (`/api/notifications`)

- `GET /api/notifications?unread=1` →
  `{items: [{id, kind, title, body, link, created_at, read}], unread_count}`. Latest 50, newest first;
  `unread_count` counts all unread. A notification with `user_id = null` is for the whole tenant, and
  reading it marks it read for everyone in the tenant.
- `POST /api/notifications/read` `{ids?: [uuid]}` → `{unread_count}`. No `ids` (or no body) marks all read;
  ids of other tenants are ignored.
- `kind` values: `document_expiry`, `document_expired`, `instrument_expiry`, `refund_follow_up`,
  `tender_closing`. `link` is an app path: `/company/documents`, `/instruments`, `/tenders/{id}/overview`.
- Daily reminders (`REMINDER_HOUR_IST`, default 08:00), dedupe key unique per tenant, never repeated:
  company document `expiry_date` in 30/7/0 days (`doc-exp:{id}:{30|7|0}`) or already expired
  (`doc-exp:{id}:expired`, once); instrument (active or refund_due) `expires_on` in 30/7/0 days
  (`inst-exp:{id}:{n}`); instrument in `refund_due` for more than 30 days, "Follow up the refund"
  (`inst-refund:{id}:{date it became refund_due}`); tender in new/reviewing/preparing closing in 3 or 1 days
  (`tender-close:{id}:{n}`). Then one email per registered user of each tenant listing that run's new
  reminders (links prefixed with `PUBLIC_APP_URL`). Email failure is logged; the notifications stay.

### Scheduler

`app/services/scheduler.py`: every job-worker process calls `tick()` once a minute (in the worker maintenance
loop). Past the configured IST time it inserts that day's job, `daily_digest` / `digest:YYYY-MM-DD` and
`daily_reminders` / `reminders:YYYY-MM-DD`, with `INSERT … ON CONFLICT DO NOTHING`, so a day runs once across
instances (and, unlike `jobs.enqueue`, a finished day is never re-queued). A process that starts after the time
still runs that day's job. Needs `JOB_WORKER_CONCURRENCY > 0`.

New settings (`render.yaml`, `.env.production.example`): `SCHEDULER_ENABLED=true`, `DIGEST_HOUR_IST=07:30`,
`REMINDER_HOUR_IST=08:00` (India time `HH:MM`), `PUBLIC_APP_URL=https://bidbharo.com`.

### Schema: `0003_phase2_alerts`

Tables `saved_searches`, `instruments`, `notifications` (idempotent `CREATE … IF NOT EXISTS`, so legacy
adoption via create_all also works). The enums are `VARCHAR` + `CHECK` constraints (no Postgres enum types).
FKs: `instruments.tender_id → tenders ON DELETE SET NULL`; tenant/user FKs cascade. Phase 2 timestamps are
written by the app in UTC (the local dev DB runs in Asia/Kolkata, so `now()` defaults would be IST).

### Deviations from the brief

- Revision id is `0003_phase2_alerts`: `alembic_version.version_num` is `varchar(32)`.
- `instruments` has one extra internal column, `status_changed_at`, which drives the 30-day refund
  follow-up (it is not in the API response).
- Enum columns are `VARCHAR` + `CHECK`, not Postgres `ENUM` types.
- The digest also respects the user-level `tender_alerts_opt_in` flag and skips guest users.
- Instrument validation errors use `detail.code = "invalid_instrument"` (the brief gave no code).
- `new_count` is `null` on POST/PATCH responses, and is counted from `created_at` before the first digest.

Tests: `tests/test_phase2.py` (9 tests) and `tests/test_migrations.py` (head is now `0003_phase2_alerts`).
Full suite: 130 passed.
