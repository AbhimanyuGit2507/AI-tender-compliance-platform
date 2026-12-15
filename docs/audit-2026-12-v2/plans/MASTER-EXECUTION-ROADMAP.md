# BidBharo Master Execution Roadmap (Plans 1–5)

> **For agentic workers:** this file sequences PLAN-1 … PLAN-5. Execute one sprint at a time, one plan phase per Claude Code session. Inside a phase use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans. Each plan's tasks use checkbox (`- [ ]`) syntax.

**Goal:** Take BidBharo from 4.1/10 to 8.5/10 market readiness in ~14.5 weeks without breaking the trust rules that make it different.

**Architecture:** Fix correctness first (S0), then add the cost ledger and runtime config spine every later feature reads (S1), then rebuild the read pipeline over the full document (S2), then layer the paid-value features on it (S3–S4), then lifecycle email (S5), the verification workbench (S6) and pricing/teams (S7).

**Spec:** `docs/audit-2026-12-v2/00-EXECUTIVE-SCORECARD.md` and audits 01–05.

## Global Constraints (apply to every sprint and every plan)

- Business rules in `docs/ROADMAP_STATUS.md` stay true at every commit: pay per stage (read 15 / eligibility 25 / bid file 60 / question 1 until pricing v2 ships in S7), each stage paid once per tender, re-runs free, first read each IST day free, company setup free capped at 30 documents a day, paid results never shown before payment (server-enforced), failed stage never charged + automatic refund, final check included in bid file.
- Every credit charge, refund and paywall check goes through `backend/app/services/credits.py`. The server decides every price.
- Only citation-verified pages reach the UI (`backend/app/services/citations.py`).
- Schema change = Alembic revision in `backend/alembic/versions/` **and** the same idempotent statement in `DEV_SCHEMA_PATCHES` (`backend/app/core/schema_patches.py`). Revision id = file stem; `down_revision` = previous stem.
- Never run `git stash`, `git reset` or `git checkout`. Change files only with edits. Commit only when the user asks; branch first if on `main`.
- Verify gate before any sprint is called done (all four green, output pasted in the PR):
  ```
  backend/.venv/bin/pytest backend/tests/ -q
  npm test
  npm run lint
  npm run build
  ```
- Never send customer company documents to a provider's free tier (Gemini free tier trains on content). `TESTING_FREE` is for dev/staging with public or synthetic NITs only.
- Model ids and prices are those verified on 2026-12-15 (02 §5). Re-check `https://ai.google.dev/gemini-api/docs/pricing` and `https://console.groq.com/docs/models` at the start of S1 and S2; `gemini-3.8-flash` doubles in price on 2027-01-01.

## Review Focus (cross-plan failure modes most likely to bite users)

1. A stage fails halfway (worker killed on deploy, provider 5xx after charge): the user must end up refunded and the stage re-locked, never charged with partial results. Owner: PLAN-1 B (per-job timeout + charge-inside-job), PLAN-5 A (reconciliation job).
2. Two requests for the same paid stage at once: one runs, one waits; a refund in one must not leak the other's result. Owner: PLAN-1 B (per-tender stage advisory lock).
3. A corrigendum moves the closing date or changes a criterion after eligibility was run: the verdict, reminders and brief must all update. Owner: PLAN-2 A.
4. Bilingual or scanned state-PWD NITs (Hindi pages, image-only annexures): extraction must still find the PQ clauses or say "not found", never default. Owner: PLAN-1 C.
5. Runtime config edited to a bad value (unknown model id, price 0, cap −1): reject on write, never crash the router or the paywall. Owner: PLAN-5 B.

---

## 1. Migration numbering (head today: `0004_citation_status`)

| Rev | File | Plan / Phase | Sprint | Contents |
|---|---|---|---|---|
| 0005 | `0005_ledger_integrity.py` | PLAN-5 A | S0 | `CHECK (credit_balance >= 0)` on `tenants`; FK `credit_ledger_and_ai_runs.tenant_id → tenants.id`; `reason` + `actor_user_id` columns on ledger; `ledger_reconciliation_runs`; one-off repair rows for tenants where `SUM(credits_delta) <> credit_balance` |
| 0006 | `0006_llm_calls.py` | PLAN-1 B | S1 | `llm_calls` (tenant, tender, job, stage_key, provider, model, prompt_version, tokens in/out/thinking/cached, cost_inr, latency_ms, ok, error_code, finish_reason, created_at) + indexes |
| 0007 | `0007_runtime_config_admin_audit.py` | PLAN-5 B | S1 | `runtime_config`, `runtime_config_versions`, `admin_audit_log` (append-only trigger), `ai_dry_runs`, `integration_events`, `users.admin_role`, `users.admin_totp_secret_enc` |
| 0008 | `0008_document_index.py` | PLAN-1 C | S2 | `document_sections`; `knowledge_chunks.search_vector` generated tsvector + GIN; `clause_ref`/`section_path` populated; `embedding_768` column (gemini-embedding-001) |
| 0009 | `0009_extraction_runs.py` | PLAN-1 C | S2 | `extraction_runs`, `extracted_fields` (value, snippet, page, citation_status, value_status); requirement columns `source_agent`, `value_status`, `section_id` |
| 0010 | `0010_corrigendum_watch.py` | PLAN-2 A | S3 | `tenders.source_irn`, `source_last_changed`; corrigendum field diff columns; `tender_field_history` |
| 0011 | `0011_boq_analysis.py` | PLAN-2 A | S3 | `boq_items` sheet/row_ref/section/is_subtotal/rate_status; `boq_findings` |
| 0012 | `0012_prebid_bidpack.py` | PLAN-2 B | S4 | `prebid_queries`, `bid_pack_items`, `final_check_runs` |
| 0013 | `0013_company_profile_v2.py` | PLAN-2 B | S4 | `company_profiles` (MSE category, Udyam validity, DPIIT, states_of_interest, enlistments, MII %), `jv_partners` |
| 0014 | `0014_email_lifecycle.py` | PLAN-4 B | S5 | `email_events`, `email_suppressions`, `consent_events`, `email_preferences`, `lifecycle_sends`, `email_campaigns`; `users.last_active_at`, `last_login_at`, `brevo_contact_id`; `email_logs.related_id`, `notifications.emailed_at`; extensions `citext`, `pgcrypto` |
| 0015 | `0015_pricing_v2.py` | PLAN-5 E | S7 | pricing v2 pack rows, `payment_orders.pack_version`, `invoice_series` (per-FY sequential counter) |
| 0016 | `0016_team_workspaces.py` | PLAN-2 C | S7 | `memberships`, roles, consultant `client_companies` |

Rule: migrations land in this order even if a sprint slips; never renumber a merged revision.

---

## 2. Sprint sequence

Backend and frontend tracks run in parallel inside a sprint. "Session" = one Claude Code session executing one plan phase.

### S0 — Stop the bleed (1 week)

Ops (owner: founder, from `docs/ROADMAP_STATUS.md` Week 0) — do first, they block testing:
- Move prod Postgres before **2026-12-19** (`pg_dump`, new managed DB or the VPS in §4, repoint `DATABASE_URL`).
- Brevo: allow the server IP or disable IP allow-listing; authenticate `bidbharo.com`.
- Set `RAZORPAY_WEBHOOK_SECRET`, `GOOGLE_CLIENT_ID`, `ADMIN_EMAILS`, `GEMINI_API_KEY`, `STORAGE_BACKEND=r2`, `APP_ENV=production`.
- Replace the `llama-3.3-70b-versatile` default (no longer Groq self-serve since 2026-08-16).

Sessions:
1. PLAN-1 Phase A — truncation detection + separate requirements call + Pydantic validation; remove invented defaults; unit double-scaling; NIT-threshold similar work + 7-year window + 7% simple; category routing; unified MSE rule; final-check leak scanner scope.
2. PLAN-5 Phase A — `0005_ledger_integrity`; admin credit endpoint (row lock, applied delta, idempotency key, 409); nightly reconciliation job; dossier field mapping; remove placebo settings and invented numbers; remove legacy `/api/plans/consume`; demo-checkout guard; webhook returns 500 on failure.
3. PLAN-4 Phase A — email hotfixes (startup guard, escape, links, sender, OTP subject/namespaces/cooldown, digest consent decoupling, newsletter abuse, webhook-path invoice, reminders fixes).
4. PLAN-3 Phase A tasks for P1 bugs only — Add-tender focus trap, TenderPage CSS split, 402 resume with `next`, "cr" → "credits", welcome-credits copy.

**Exit gate S0**
- Verify gate green.
- New tests: `test_extraction_length_finish_reason_fails_and_refunds`, `test_similar_work_uses_nit_threshold_and_window`, `test_admin_deduct_cannot_diverge_ledger`, `test_reconciliation_reports_zero_divergence`, `test_otp_not_in_subject`, `test_digest_sent_without_marketing_consent`.
- Manual: OTP email received in prod; one real 150-page CPWD pack yields ≥15 requirements; `SELECT … HAVING credit_balance <> SUM(credits_delta)` returns 0 rows.

### S1 — Observability + config spine (1 week)

Sessions:
1. PLAN-5 Phase B — `0007_runtime_config_admin_audit`; `RuntimeConfig` service (30 s cache, version bump invalidation, schema-validated writes); credits.py reads `pricing.*`; public `GET /api/config/public` (costs, free caps) and `GET /api/config/flags` (`flags.*`); Admin AI console v0 (profile switch), unit economics v0, jobs monitor v0.
2. PLAN-1 Phase B — `0006_llm_calls`; `LLMProvider` protocol (`GeminiProvider` on `google-genai`, `GroqProvider`); router resolves `ai.profile` + `ai.stage.<key>`; circuit breaker; per-call cost rows; per-job timeout; per-tender stage lock; eval harness `backend/app/evals/` + gold packs `backend/evals/gold/` (set `smoke10`).
3. PLAN-3 Phase A remainder — tokens v2, fonts (IBM Plex Sans + Plex Sans Devanagari + Plex Mono), primitives (Input, Select, Table, Progress), contrast and touch-target fixes, mobile nav.
4. Sentry FE + BE (DSNs from env; PII scrubbing on).

**Exit gate S1**
- Every LLM call in a full tender run has an `llm_calls` row with non-zero tokens and `cost_inr`.
- Changing `ai.profile` in Admin changes the model of the next call within 30 s, no redeploy; the change appears in `admin_audit_log`.
- `python -m app.evals.run --profile PRODUCTION_BALANCED --packs all --out evals/results/<YYYY-MM-DD>.json` prints a scorecard (baseline committed to `backend/evals/results/2026-12-baseline.json`).
- Lighthouse a11y ≥95 on `/today` and `/tenders/:id/eligibility`.

### S2 — Full-document pipeline (2 weeks)

Sessions: PLAN-1 Phase C (two sessions: C1 triage/section map/OCR/indexing + `0008`; C2 specialist agents/verification/SSE + `0009`).

**Exit gate S2** (eval on 30 gold packs, PRODUCTION_BALANCED)
- Field recall ≥0.90 on EMD, estimated cost, closing date, bid validity, turnover, similar work, bid capacity, MSE clause.
- Verified-citation rate ≥0.85; value-in-snippet mismatch ≤2%.
- p50 read ≤90 s, p95 ≤180 s for 120 pages; first SSE step event ≤5 s after upload.
- Read AI cost p50 ≤₹25 (from `llm_calls`).
- No requirement shown with a defaulted value.

### S3 — Corrigendum + BOQ (2 weeks)

Sessions: PLAN-2 Phase A (A1 corrigendum watch + `0010`; A2 BOQ analyzer + `0011`).

**Exit gate S3**
- Gold corrigendum set (10 cases: date extension, EMD change, criterion relaxation, BOQ quantity change): field diff correct on ≥9; `tenders.closing_at` updated with history row; replacement requirement inserted; eligibility auto re-run (free).
- BOQ: ≥95% of item rows parsed on 10 GePNIC `.xls` sheets; subtotal rows excluded from totals; sort numeric.
- Corrigendum notification created within one poll cycle of ITR `last_changed`.

### S4 — Decision + submission (2 weeks)

Sessions: PLAN-2 Phase B (B1 company profile v2 + exemption/preference engine + JV + readiness gate + `0013`; B2 brief + pre-bid + bid pack v2 + `0012`), PLAN-1 Phase D (compliance engine v2, bid pack synthesis + reviewer), PLAN-3 Phase B part 1 (decision bar + Go/No-Go card).

**Exit gate S4**
- `GET /api/tenders/{id}/brief` returns verdict, blockers, cash locked, next action for every gold pack; locked fields stay hidden before payment (server test).
- Final check on 5 complete gold bids: 0 false CRITICAL findings; real traps (missing EMD on works, expired certificate at closing date) caught on 5 seeded-defect bids.
- Pre-bid queries: every row has a verified clause citation.

### S5 — Brevo lifecycle (1.5 weeks)

Sessions: PLAN-4 Phase B (B1 `0014` + client + webhook + suppression + consent; B2 sync + flows + preference center), PLAN-5 Phase C (email console).

**Exit gate S5**
- SPF/DKIM/DMARC pass on `mail.bidbharo.com` (mail-tester ≥9/10).
- Sandbox suite: every flow renders and sends with `"headers": {"X-Sib-Sandbox": "drop"}`; `lifecycle_sends` idempotent on re-run.
- Webhook `hard_bounce` → suppression row → next send skipped, in a test.
- One-click unsubscribe works without login (RFC 8058 POST).

### S6 — Workbench + admin hardening (2 weeks)

Sessions: PLAN-3 Phase B part 2 (split-pane Workbench with pdf.js text layer, list↔page sync, SSE progress, streaming Ask), PLAN-5 Phase D (RBAC roles, step-up OTP, support ops, Admin UI on `src/ui`).

**Exit gate S6**
- Playwright visual smoke (`npm run test:e2e`) green on Workbench, Brief, Eligibility, Billing at 1440/1024/390 widths.
- Moderated test with 3 contractors: verify 30 clauses in ≤6 minutes median.
- Every admin money/config write requires step-up within 10 minutes and writes `admin_audit_log` with IP/UA.

### S7 — Pricing v2 + pipeline board + teams (2 weeks)

Sessions: PLAN-5 Phase E (`0015_pricing_v2`, GST-correct sequential invoices, IGST/CGST+SGST by place of supply, credit validity job), PLAN-3 Phase C (board DnD, deadline calendar, `.ics`), PLAN-2 Phase C (`0016_team_workspaces`, consultant multi-company).

**Exit gate S7**
- Unit economics dashboard: GM ≥60% on the cheapest pack, ≥70% blended, over the last 14 days of real runs.
- Invoice series has no gaps per FY; IGST applied when buyer state ≠ seller state (CA sign-off recorded).
- Consultant switches between 2 client companies without re-login; eligibility runs against the selected company.

---

## 3. Sprint-to-plan matrix

| Sprint | PLAN-1 AI | PLAN-2 Product | PLAN-3 UI | PLAN-4 Email | PLAN-5 Admin |
|---|---|---|---|---|---|
| S0 | A | — | A (P1 bugs) | A | A |
| S1 | B | — | A | — | B |
| S2 | C | — | — | — | — |
| S3 | — | A | — | — | — |
| S4 | D | B | B (brief) | — | — |
| S5 | — | — | — | B | C |
| S6 | — | — | B (workbench) | — | D |
| S7 | — | C | C | — | E |

Dependencies: PLAN-1 B needs PLAN-5 B's `RuntimeConfig` (land 0007 before router changes; until then the router reads env defaults through the same interface). PLAN-2 needs PLAN-1 C's `extracted_fields`. PLAN-3 B needs PLAN-2 B's `/brief` and PLAN-1 C's `/events`. PLAN-5 C needs PLAN-4 B's tables.

---

## 4. VPS production deployment checklist

Render free sleeps (scheduler runs late or never), has no static IP for Brevo allow-listing and shares CPU between API and ingestion. Move API + worker to a VPS (or a paid always-on instance) before S2.

**Host**
- [ ] Ubuntu 24.04 LTS, ≥4 vCPU / 8 GB RAM (ingestion + embeddings), static IPv4, Mumbai/Chennai region (latency + data residency).
- [ ] Non-root deploy user, SSH keys only, `PasswordAuthentication no`, `ufw` allow 22/80/443 only, `fail2ban`, unattended-upgrades.
- [ ] Docker Engine + Compose v2. Services: `api` (uvicorn, 2 workers), `worker` (job loop, `JOB_WORKER_CONCURRENCY=2`, separate container so ingestion never starves the API), `caddy` (TLS + HTTP/2 + gzip/zstd), optional `redis` (OTP store, rate limits). One `scheduler` flag on exactly one worker (`SCHEDULER_ENABLED=true` only there).
- [ ] Postgres 16 + pgvector: managed (preferred) or a separate container with a dedicated volume; `sslmode=verify-full` with the CA cert (today TLS runs with `CERT_NONE`, `backend/app/core/database.py:32-37`).

**Secrets and config**
- [ ] `.env` from a secrets store, `chmod 600`, never in the image: `APP_ENV=production`, `APP_SECRET_KEY` (≥48 chars), `DATABASE_URL`, `GEMINI_API_KEY` (paid tier), `GROQ_API_KEY` (paid Developer tier), `BREVO_API_KEY`, `BREVO_WEBHOOK_TOKEN`, `RAZORPAY_KEY_ID/SECRET/WEBHOOK_SECRET`, `GOOGLE_CLIENT_ID`, `ITR_API_KEY`, `SENTRY_DSN`, `PUBLIC_APP_URL=https://bidbharo.com`, `CORS_ORIGINS=https://bidbharo.com,https://www.bidbharo.com` (drop the `*.vercel.app` regex, `backend/app/main.py:229`).
- [ ] Startup refuses to boot in production if any of `APP_SECRET_KEY`, `BREVO_API_KEY`, `RAZORPAY_WEBHOOK_SECRET`, `GEMINI_API_KEY` is empty (PLAN-4 A + PLAN-5 A add the guards).
- [ ] Fix `render.yaml` env names (`ENVIRONMENT`/`SECRET_KEY` → `APP_ENV`/`APP_SECRET_KEY`) or delete it once off Render.

**Deploy**
- [ ] Image built in CI, tagged with git SHA; `alembic upgrade head` runs once as a release step before new containers start (startup already refuses to boot on migration failure, `backend/app/main.py:67-69`).
- [ ] Take `pg_dump -Fc` before every migration; keep 7 daily + 4 weekly; test restore monthly into staging.
- [ ] Graceful shutdown: worker drains (job cancel returns the job without spending an attempt, `backend/app/services/jobs.py:205-210`); `stop_grace_period: 120s`.
- [ ] Rollback = previous image tag + `alembic downgrade` only for migrations whose downgrade is tested; otherwise forward-fix.

**Edge and integrations**
- [ ] DNS: `api.bidbharo.com` → VPS; SPF `include:spf.brevo.com`, Brevo DKIM CNAMEs, DMARC `p=none` → `quarantine` after 2 clean weeks (04 §3).
- [ ] Brevo: add the VPS static IP to the API key allow-list; webhook URL `https://api.bidbharo.com/api/webhooks/brevo` with bearer token; Caddy allows Brevo ranges `1.179.112.0/20`, `172.246.240.0/20` on that path.
- [ ] Razorpay webhook URL `https://api.bidbharo.com/api/plans/razorpay/webhook`, events `payment.captured`, `payment.failed`, `order.paid`, `refund.processed`.
- [ ] Vercel frontend `VITE_API_URL=https://api.bidbharo.com`.
- [ ] Storage on R2 (`STORAGE_BACKEND=r2`); no tender files on the VPS disk.

**Observability and ops**
- [ ] Sentry FE + BE; structlog JSON to stdout → Docker log rotation (`max-size 50m`, `max-file 5`) or Loki.
- [ ] Uptime checks on `/api/health/deep` (DB, job queue age, provider breaker state) every 1 min with alert to founder email + phone.
- [ ] Alerts: job queue oldest `queued` > 10 min; failed jobs > 5/h; Brevo hard-bounce rate > 2%/day; AI spend > `ai.budget.daily_inr_global`; reconciliation divergence > 0.
- [ ] OpenAPI docs disabled in production (`backend/app/main.py:104-106`).
- [ ] Rate limits on billing, RAG, uploads, admin and invoice routes (today only 5 auth prefixes, `backend/app/main.py:157-211`).

---

## 5. Cross-plan contracts (single owner each)

| Contract | Owner | Consumers |
|---|---|---|
| `GET /api/config/public` (costs, free caps), `GET /api/config/flags` (`flags.*`) | PLAN-5 B3 | PLAN-3 |
| `RuntimeConfig` service, `admin_audit_log` writer | PLAN-5 B1–B2 | PLAN-1, PLAN-4 |
| `ai_profiles.py` (`PROFILE_DEFAULTS`, `ALLOWED_MODELS`), `resolve_route`, prompts `backend/app/prompts/<stage_key>/vN.md`, `pipeline.run_read(persist=False, dry_run_id=…)`, `evals.run_eval` | PLAN-1 B–C | PLAN-5 B6 |
| `GET /api/tenders/{id}/events` (SSE), streaming `POST /api/rag/{id}/query`, `GET /api/tenders/{id}/sections` | PLAN-1 C | PLAN-3 B |
| `GET /api/tenders/{id}/brief`, `profile_readiness(db, tenant_id)`, free-question counter, `POST /api/discovery/{irn}/shortlist` | PLAN-2 B / C | PLAN-3, PLAN-4 |
| `GET /api/tenders/{tender_id}/documents/{document_id}/file` | PLAN-3 B6 | PLAN-3 |
| `money_parse.py` (₹/Rs./lakh/crore/in-words), `rule_whitelist.py` (only legal citations allowed in narratives) | PLAN-1 A / PLAN-2 B | PLAN-1, PLAN-2 |
| Eligibility + bid-file runs as jobs: `202 {job_id}`, 409 `stage_running` / `tender_not_ready` / `profile_incomplete` | PLAN-2 B0, B7 | PLAN-1, PLAN-3 |
| `X-Company-Id` header; 403 `role_cannot_spend`, 409 `member_limit_reached` | PLAN-2 C2 | PLAN-3, PLAN-5 |
| `/api/admin/email/*` base router | PLAN-4 B10 | PLAN-5 C1 (guardrails), C2 (screen) |
| Job kinds `ledger_reconcile`, `payment_reconcile`, `credit_expiry`, `ai_dry_run`, `ai_eval_run` | PLAN-5 | — |

## 6. Definition of done for the whole roadmap

- Overall score re-audited ≥8.5/10 with the same weights as `00-EXECUTIVE-SCORECARD.md`.
- 50-pack gold eval (`docs/ROADMAP_STATUS.md` Phase 1 item) green on PRODUCTION_BALANCED.
- Free-read → paid conversion and 30-day paid retention tracked in Admin unit economics, with a baseline from S1.
- `docs/ROADMAP_STATUS.md` updated at the end of every sprint.
