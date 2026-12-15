# Admin Control Plane Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the admin area from a placebo dashboard into a control plane the founder can run the business from: correct ledger maths, runtime config read by the code, AI router and economics consoles, support ops, email control, RBAC with step-up, append-only audit, and GST-compliant pricing v2.

**Architecture:** All credit maths stays in `backend/app/services/credits.py`. A new `runtime_config` service (DB table + 30 s per-process cache + version invalidation) replaces hard-coded prices, caps, model routes, email toggles and flags. Every admin write goes through `require_admin(capability, step_up)` and `write_admin_audit()` into an append-only, hash-chained `admin_audit_log`. Admin screens are rebuilt under `src/screens/admin/` on the `src/ui` design system.

**Tech Stack:** FastAPI, async SQLAlchemy, Postgres 15 (pgvector host), Alembic, pydantic v2 `TypeAdapter`, pyotp, cryptography (Fernet), React 19 + react-router 7 + TanStack Query, Vitest, Playwright (setup owned by PLAN-3).

**Spec:** [`docs/audit-2026-12-v2/05-ADMIN-CONTROL-PLANE-AUDIT.md`](../05-ADMIN-CONTROL-PLANE-AUDIT.md). Executors read both. Sprint order and cross-plan contracts: [`MASTER-EXECUTION-ROADMAP.md`](MASTER-EXECUTION-ROADMAP.md).

## Global Constraints

- Verify gate before any task is called done: `backend/.venv/bin/pytest backend/tests/ -q`, `npm test`, `npm run lint`, `npm run build` (backend suite needs local Postgres from `backend/.env`, ~2 min).
- Never run `git stash`, `git reset` or `git checkout`. The tree carries large uncommitted work. Change files only with edits; commit only the files of the task.
- Every schema change: an Alembic revision in `backend/alembic/versions/` (file `NNNN_desc.py`, `revision` = file stem, `down_revision` = previous stem, idempotent `op.execute("... IF NOT EXISTS ...")`, matching `downgrade`) **and** the same idempotent statements appended to `DEV_SCHEMA_PATCHES` in `backend/app/core/schema_patches.py`.
- Revisions owned here: `0005_ledger_integrity` (down `0004_citation_status`), `0007_runtime_config_admin_audit` (down `0006_llm_calls`, owned by PLAN-1), `0015_pricing_v2` (down `0014_email_lifecycle`, owned by PLAN-4).
- All credit changes, charges, refunds and paywall checks live in `backend/app/services/credits.py` (`CLAUDE.md`).
- Admin roles: `support`, `ops`, `finance`, `superadmin` in `users.admin_role`. Router profiles: `TESTING_FREE`, `PRODUCTION_BALANCED`, `PRODUCTION_MAX_QUALITY`.
- Runtime config keys exactly: `pricing.stage_costs` (default `{"read":15,"eligibility":25,"bid_file":60,"question":1}`), `pricing.free_daily_reads` (1), `pricing.company_doc_reads_per_day` (30), `pricing.signup_bonus_credits` (25, granted only after email verification), `pricing.question_free_per_tender` (20), `pricing.credit_validity_days` (365), `ai.profile`, `ai.stage.<stage_key>`, `ai.prompt.<stage_key>`, `ai.budget.daily_inr_global`, `ai.budget.per_tenant_daily_inr`, `email.automation.<flow_key>`, `email.sandbox`, `flags.<name>`, `billing.seller`.
- Flags: `maintenance_mode`, `ai_paused`, `guest_trials`, `experimental_ai`, `corrigendum_watch`, `boq_analyzer`, `prebid_generator`, `workbench_ui`.
- Secrets (API keys, DB URL, `APP_SECRET_KEY`) never go into `runtime_config`.
- Money in paise (integers) in new code; never `Float`.
- Copy: "credits" in full, never "Cr"/"cr" for credits (₹ crore uses "Cr").
- Never send customer company documents to a free-tier model (free tier trains on content).
- Tests: real local Postgres, `@pytest.mark.asyncio`, `create_app()` + `httpx.ASGITransport`, helpers in the style of `backend/tests/test_credits_metering.py:28-60`.

## Review Focus

1. **Concurrent customer charge + admin adjustment** — wallet and `SUM(ledger)` must stay equal; covered by `test_admin_adjust_concurrent_with_charge_keeps_ledger_equal_to_balance` (Task A2).
2. **Runtime config DB outage at cold start** — requests must use code defaults, never 500; covered by `test_get_returns_default_when_db_unreachable_and_cache_empty` (Task B2).
3. **Maintenance mode during a payment** — Razorpay webhook and verify must still settle; covered by `test_maintenance_mode_allows_razorpay_webhook_and_verify` (Task B5).
4. **Admin fails a queued ingest job** — the read must be refunded exactly once; covered by `test_admin_fail_job_runs_on_failure_hook_and_refunds_once` (Task B7).
5. **Support role reading a tenant** — no raw email, GSTIN or PAN in any `support` response; covered by `test_support_dossier_masks_pii` (Task D3).

---

## Phase A — S0: ledger integrity, honest admin, payment hardening

### Task A1: Migration `0005_ledger_integrity`

**Files:**
- Create: `backend/alembic/versions/0005_ledger_integrity.py`
- Modify: `backend/app/core/schema_patches.py` (append to `DEV_SCHEMA_PATCHES`)
- Modify: `backend/app/models/models.py` (`CreditLedgerEntry`: add `reason: Mapped[str|None]`, `actor_user_id: Mapped[uuid.UUID|None]`; `Tenant`: `CheckConstraint("credit_balance >= 0", name="ck_tenants_balance_nonneg")`; new model `LedgerReconciliationRun`)
- Test: `backend/tests/test_ledger_integrity.py`

**Interfaces:**
- Produces: columns `credit_ledger_and_ai_runs.reason TEXT`, `.actor_user_id UUID`; constraint `ck_tenants_balance_nonneg`; FK `fk_ledger_tenant` (NOT VALID); table `ledger_reconciliation_runs(id, started_at, finished_at, tenants_checked, mismatches, orphan_rows, details_jsonb)`; repair rows `operation_type='ledger_repair'`, key `repair:0005:{tenant_id}`. DDL exactly as 05 §5.1.

- [ ] **Step 1: Write failing tests**

```python
@pytest.mark.asyncio
async def test_balance_cannot_go_negative():
    tenant_id, _, _ = await _tenant(balance=5)
    async with db_session() as db:
        with pytest.raises(IntegrityError):
            await db.execute(text("UPDATE tenants SET credit_balance = -1 WHERE id = :id"), {"id": tenant_id})
            await db.commit()

@pytest.mark.asyncio
async def test_ledger_row_accepts_reason_and_actor():
    # insert CreditLedgerEntry(reason="x"*12, actor_user_id=uuid4()) -> reads back equal
```

- [ ] **Step 2:** Run `backend/.venv/bin/pytest backend/tests/test_ledger_integrity.py -q`. Expected: FAIL (no constraint / no column).
- [ ] **Step 3:** Write the revision with the DDL from 05 §5.1 (columns, repair INSERT, CHECK, FK NOT VALID, `ledger_reconciliation_runs`); `downgrade` drops the table, constraint, FK and columns (repair rows stay). Mirror the idempotent statements in `DEV_SCHEMA_PATCHES`. Update models.
- [ ] **Step 4:** Run the test file and `backend/.venv/bin/pytest backend/tests/test_migrations.py -q`. Expected: PASS.
- [ ] **Step 5: Commit**

```bash
git add backend/alembic/versions/0005_ledger_integrity.py backend/app/core/schema_patches.py backend/app/models/models.py backend/tests/test_ledger_integrity.py
git commit -m "feat(ledger): 0005 ledger integrity: non-negative balance, reason/actor columns, repair rows"
```

### Task A2: `credits.admin_adjust` and the fixed admin credit endpoint

**Files:**
- Modify: `backend/app/services/credits.py` (new function + `AdjustResult` dataclass)
- Modify: `backend/app/api/admin.py:45-48` (`CreditGrantRequest`), `:379-425` (endpoint)
- Modify: `backend/app/api/plans.py:201-245` (`/plans/top-up` → 410)
- Test: `backend/tests/test_admin_credits.py`

**Interfaces:**
- Consumes: A1 columns.
- Produces:
  - `@dataclass class AdjustResult: ledger_id: uuid.UUID; old_balance: int; new_balance: int; replayed: bool`
  - `async def admin_adjust(db: AsyncSession, tenant_id: uuid.UUID, actor_user_id: uuid.UUID, delta: int, reason: str, client_key: str) -> AdjustResult` — does not commit; raises `HTTPException(409, {"code":"insufficient_balance","available":int,"requested":int})`; idempotency key `adm:{tenant_id}:{client_key}`; atomic `UPDATE tenants SET credit_balance = credit_balance + :delta WHERE id=:id AND credit_balance + :delta >= 0 RETURNING credit_balance` inside a SAVEPOINT with the ledger insert (same pattern as `charge()`, `credits.py:154-187`).
  - `CreditGrantRequest`: `delta: int` (`!= 0`, `abs <= 100000`), `reason: str` (min 10), `idempotency_key: str` (8–64, `[A-Za-z0-9-]`).
  - Response `{"tenant_id","old_balance","new_balance","ledger_id","replayed"}`.

- [ ] **Step 1: Write failing tests**

```python
async def test_admin_deduct_more_than_balance_is_rejected_not_clamped():
    # balance 30, delta -100 -> 409 code insufficient_balance, available 30, requested -100; balance still 30; no ledger row

async def test_admin_adjust_writes_applied_delta_and_reason():
    # balance 30, delta -30 -> new_balance 0; ledger row credits_delta -30, reason == body.reason, actor_user_id == admin id

async def test_admin_adjust_replay_with_same_key_returns_original():
    # two POSTs same idempotency_key +50 -> second replayed True; balance +50 once; one ledger row

async def test_admin_adjust_concurrent_with_charge_keeps_ledger_equal_to_balance():
    # balance 30; asyncio.gather(charge(eligibility), admin_adjust(+50)) x 20 iterations
    # assert balance == SUM(credits_delta) for tenant every time

async def test_admin_adjust_rejects_zero_and_huge_delta():
    # delta 0 -> 422; delta 100001 -> 422

async def test_plans_top_up_is_gone():
    # POST /api/plans/top-up -> 410 code use_admin_credits
```

- [ ] **Step 2:** Run `backend/.venv/bin/pytest backend/tests/test_admin_credits.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement `admin_adjust`; rewrite the endpoint to call it and `log_audit_event(..., request=request)` with `{"requested":..,"applied":..,"old_balance":..,"new_balance":..,"reason":..}` (switches to `write_admin_audit` in Task B1). Replace `/plans/top-up` body with `raise HTTPException(410, {"code":"use_admin_credits"})`.
- [ ] **Step 4:** Run the test file and `backend/tests/test_credits_metering.py`. Expected: PASS.
- [ ] **Step 5: Commit** `fix(admin): reject over-deduction, lock wallet, idempotent admin credit adjustments`

### Task A3: Nightly ledger reconciliation job

**Files:**
- Create: `backend/app/services/ledger_reconcile.py`
- Modify: `backend/app/services/jobs.py:364-379` (register kind), `backend/app/services/scheduler.py:58-78` (enqueue after 02:30 IST, dedupe `ledger-reconcile:YYYY-MM-DD`)
- Modify: `backend/app/api/admin.py` (two endpoints)
- Test: `backend/tests/test_ledger_reconcile.py`

**Interfaces:**
- Produces: `KIND_LEDGER_RECONCILE = "ledger_reconcile"`; `async def run_ledger_reconcile(payload: dict, ctx: JobContext) -> uuid.UUID` (returns run id); `GET /api/admin/ledger/reconciliation` → `{"last_run":{...}}`; `POST /api/admin/ledger/reconciliation/run` → 202 `{"job_id"}`; `POST /api/admin/tenants/{id}/ledger-repair` `{"reason","expected_diff"}` → `{"ledger_id","credits_delta"}`, 409 `diff_changed` if live diff ≠ `expected_diff`.

- [ ] **Step 1: Write failing tests**

```python
async def test_reconcile_reports_mismatch_without_fixing():
    # tenant balance 30, insert stray ledger row -70 -> run -> mismatches == 1, details[0].diff == 70; balance unchanged

async def test_reconcile_clean_db_reports_zero():
async def test_scheduler_enqueues_reconcile_once_per_ist_day():
    # tick(now=02:31 IST) twice -> one jobs row with dedupe_key ledger-reconcile:<date>
async def test_ledger_repair_refuses_when_diff_changed():
```

- [ ] **Step 2:** Run `backend/.venv/bin/pytest backend/tests/test_ledger_reconcile.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement with the SQL in 05 §7.2.4 plus an orphan count; write `ledger_reconciliation_runs`; log `ledger_mismatch` at error level on mismatches (Sentry picks it up in S1). Add `reconcile_hour_ist: float = 2.5` to `be/core/config.py`.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(ledger): nightly reconciliation job and repair endpoint`

### Task A4: Honest metrics and dossier

**Files:**
- Modify: `backend/app/api/admin.py:80-202` (metrics), `:285-376` (dossier: audited read later in B1)
- Modify: `src/components/admin/AdminOverviewTab.jsx:115-129, 188, 210, 24, 40`
- Modify: `src/components/admin/AdminModals.jsx:210-216, 258-277`
- Modify: `src/pages/Admin.jsx:72-93, 164-217, 264-265, 552-557`
- Test: `backend/tests/test_admin_metrics.py`

**Interfaces:**
- Produces: metrics response keys `revenue_inr_incl_gst`, `revenue_30d_inr_incl_gst`, `paying_tenants` (= tenants with ≥1 `payment_orders` `status='paid' AND mode != 'demo'`), `tenants_total` and `tenants_active` excluding tenants whose only user `is_anonymous`, `stage_counts` `{"read","eligibility","bid_file"}` from distinct `(tenant_id, tender_id)` with `debit:*`/`daily-free:*` ledger keys minus refunded, `credits_minted` excluding `refund:*` rows, `credits_burned_net` = debits − refunds. Remove `tokens_processed` and `gross_software_margin_pct` until B6.

- [ ] **Step 1: Write failing tests**

```python
async def test_paying_tenants_counts_paid_orders_not_plan_tier():
    # tenant A plan_tier='growth_pack' no orders; tenant B free with one paid order -> paying_tenants == 1 (of these two)
async def test_stage_counts_use_ledger_not_status():
async def test_anonymous_tenants_excluded_from_totals():
```

- [ ] **Step 2:** Run `backend/.venv/bin/pytest backend/tests/test_admin_metrics.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement. Frontend: delete the hard-coded model line and margin banner; render `ErrorState`-style message instead of ₹0.00 on fetch error; dossier reads `ledger`, `delta`, `key`, `value` and lists `users`; remove fake fallback plans and the default-overwrite path; hide the Economics and Governance tabs (remove from the tab list at `Admin.jsx:552-557`); rename "MRR" → "Revenue (30 days, incl. GST)".
- [ ] **Step 4:** Run backend test, `npm test`, `npm run lint`, `npm run build`. Expected: PASS; `grep -n "Llama 3.3\|85%" src/components/admin` returns nothing.
- [ ] **Step 5: Commit** `fix(admin): real metrics, working dossier, remove placebo tabs and invented numbers`

### Task A5: Payment and pack hardening

**Files:**
- Modify: `backend/app/api/plans.py:115-117, 273-338, 462, 583-588, 735-739, 881-890, 1053-1056`; `backend/app/api/admin.py:64`; `backend/app/core/config.py:23, 135, 163`
- Modify: `backend/app/api/admin.py:739-770` (mask OTP)
- Modify: `src/services/api.js:722` (delete `consume`)
- Modify: `backend/app/api/auth.py:160-191, 393-397, 541-565` (signup bonus after verification)
- Test: `backend/tests/test_payments_hardening.py`

**Interfaces:**
- Produces: `POST /api/plans/consume` → 410 `endpoint_removed`; demo orders only when `app_env == "development" and allow_demo_checkout`; webhook unexpected exception → 500; verify with Razorpay fetch error → 202 `{"status":"pending"}`; unknown invoice → 404 `invoice_not_found`; `_normalize_pack_credits` removed; `PACK_CONFIG` used only when zero active DB packs; `PlanUpsertRequest.price_inr` `gt=0`; `admin_emails` default `""`; email-log `subject` masked with `re.sub(r"\b\d{6}\b", "••••••", s)` for `template_type == "otp"`; `def grant_signup_bonus(db, tenant_id) -> bool` in `credits.py` (idempotency key `signup-bonus:{tenant_id}`, amount from `pricing.signup_bonus_credits` after B2, constant 25 until then), called on first verified sign-in (OTP verify, Google) and on email verification — not on unverified password register.

- [ ] **Step 1: Write failing tests**

```python
async def test_consume_endpoint_removed():                       # 410
async def test_demo_checkout_refused_outside_development():      # app_env='staging' -> 403/400, no credits
async def test_webhook_returns_500_on_processing_error():        # monkeypatch grant to raise -> 500
async def test_verify_pending_when_razorpay_fetch_fails():       # 202 status pending, no credits yet
async def test_unknown_invoice_is_404():
async def test_db_pack_with_50_credits_grants_50():
async def test_retired_code_pack_not_purchasable_when_db_has_packs():
async def test_zero_price_pack_rejected():                       # 422
async def test_email_logs_mask_otp_codes():
async def test_password_signup_gets_no_bonus_until_verified():
async def test_signup_bonus_granted_once_on_verified_login():
```

- [ ] **Step 2:** Run `backend/.venv/bin/pytest backend/tests/test_payments_hardening.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement each item. Replace "90-day validity" copy in `plans.py:84-110, 144, 460` and the invoice email template with "Credits valid for 12 months" (enforced in Task E3); remove pack feature lines that promise unbuilt features.
- [ ] **Step 4:** Run the file plus `test_razorpay_endpoints.py`, `test_credits_metering.py`, `test_auth_edge_cases.py`. Expected: PASS.
- [ ] **Step 5: Commit** `fix(payments): remove /consume, guard demo checkout, webhook retries, honest invoices and packs`

---

## Phase B — S1: config spine, audit log, AI console v0, economics v0, jobs v0

### Task B1: Migration `0007_runtime_config_admin_audit` and the audit writer

**Files:**
- Create: `backend/alembic/versions/0007_runtime_config_admin_audit.py` (down_revision `0006_llm_calls`)
- Modify: `backend/app/core/schema_patches.py`, `backend/app/models/models.py` (`RuntimeConfig`, `RuntimeConfigVersion`, `AdminAuditLog`, `AiDryRun`, `IntegrationEvent`; `User.admin_role`, `User.admin_totp_secret_enc`)
- Create: `backend/app/services/admin_audit.py`
- Modify: `backend/app/core/security.py:156-205` (delete `require_role`; add `AdminActor`, `require_admin`)
- Test: `backend/tests/test_admin_audit.py`

**Interfaces:**
- Produces:
  - DDL exactly as 05 §5.3 (tables, triggers, `users.admin_role` with existing `role in ('admin','superadmin')` → `superadmin`).
  - `@dataclass(frozen=True) class AdminActor: user_id: uuid.UUID; email: str; role: str; ip: str|None; user_agent: str|None; request_id: str|None; step_up: bool`
  - `CAPABILITIES: dict[str, set[str]]` (capability → roles) matching the table in 05 §7.6; `def require_admin(capability: str, step_up: bool = False) -> Callable[..., Awaitable[AdminActor]]`. Phase B accepts any user with `admin_role` set or the `ADMIN_EMAILS` bootstrap (only when no superadmin exists) as `superadmin`; capability enforcement is switched on in D1.
  - `async def write_admin_audit(db, actor: AdminActor, action: str, *, target_type: str|None=None, target_id: str|None=None, tenant_id: uuid.UUID|None=None, before: dict|None=None, after: dict|None=None, reason: str|None=None) -> int` — takes `pg_advisory_xact_lock(hashtext('admin_audit_log'))`, reads the last `row_hash`, computes `row_hash = sha256(prev_hash + canonical_json(...))`, inserts, **raises** on failure.
  - `async def verify_chain(db, from_id: int = 0) -> tuple[int, int|None]` (checked, first broken id).

- [ ] **Step 1: Write failing tests**

```python
async def test_admin_audit_log_rejects_update_and_delete():
    # insert via write_admin_audit; UPDATE -> raises 'admin_audit_log is append-only'; DELETE -> same
async def test_hash_chain_links_rows_and_verifies():
    # 3 writes -> verify_chain == (3, None); row 2 prev_hash == row 1 row_hash
async def test_audit_write_failure_aborts_admin_action():
    # monkeypatch write_admin_audit to raise -> POST /api/admin/tenants/{id}/credits -> 500, balance unchanged
async def test_existing_admin_role_migrated_to_superadmin():
```

- [ ] **Step 2:** Run `backend/.venv/bin/pytest backend/tests/test_admin_audit.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement; switch every existing admin write in `admin.py` from `log_audit_event` to `write_admin_audit` with before/after; dossier read writes `pii.read`.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(admin): 0007 runtime config + append-only hash-chained admin audit log`

### Task B2: `runtime_config` service

**Files:**
- Create: `backend/app/services/runtime_config.py`
- Test: `backend/tests/test_runtime_config.py`

**Interfaces:**
- Consumes: B1 tables, `write_admin_audit`.
- Produces: `ConfigKey`, `CONFIG_SCHEMA`, `get`, `get_prefix`, `set_value`, `reset_value`, `invalidate` exactly as 05 §6.1; `ConfigChange(key, value, version, is_default)`; `TTL_SECONDS = 30`; refresh query `SELECT COALESCE(MAX(version),0) FROM runtime_config_versions`; pattern keys `ai.stage.*`, `ai.prompt.*`, `email.automation.*`, `flags.*`. Defaults from Global Constraints. `class UnknownConfigKey(ValueError)`; `ValidationError` surfaces as 422 in the API.

- [ ] **Step 1: Write failing tests**

```python
async def test_get_returns_code_default_when_no_row():
    assert await runtime_config.get("pricing.stage_costs") == {"read": 15, "eligibility": 25, "bid_file": 60, "question": 1}
async def test_set_value_visible_after_invalidate_and_versions_row_written():
async def test_other_process_sees_change_after_ttl():
    # set via raw SQL insert into runtime_config + versions; freeze time +31 s -> get returns new value
async def test_invalid_value_rejected():                       # pricing.free_daily_reads = -1 -> ValidationError
async def test_unknown_key_rejected():                         # UnknownConfigKey
async def test_get_returns_default_when_db_unreachable_and_cache_empty():
    # monkeypatch session factory to raise -> get() returns default, no exception
async def test_stored_invalid_json_falls_back_to_default():
async def test_reset_value_restores_default_and_bumps_version():
```

- [ ] **Step 2:** Run `backend/.venv/bin/pytest backend/tests/test_runtime_config.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement. Inject a clock (`_now = time.monotonic`) for TTL tests.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(config): DB-backed runtime config with 30 s cache and versioned history`

### Task B3: Credits read runtime config; `/api/config/public` and `/api/config/flags`

**Files:**
- Modify: `backend/app/services/credits.py:31-49, 76-77, 149-151, 416-450`, `backend/app/api/rag.py:56`, `backend/app/api/plans.py:176-178`
- Create: `backend/app/api/config_public.py`; Modify: `backend/app/main.py` (include router)
- Modify: `src/data/tender.js:14`, `src/data/hooks.js:198`, `src/screens/public/Pricing.jsx:10-15`
- Test: `backend/tests/test_config_driven_pricing.py`, `src/data/hooks.test.js`

**Interfaces:**
- Produces: `async def stage_cost(stage: str) -> int` and `async def stage_costs() -> dict[str,int]` in `credits.py` (product and internal stage names both accepted); `free_daily_reads()`, `company_doc_reads_per_day()`; question charge skipped while `questions_on_tender < pricing.question_free_per_tender` (count of `rag_query` rows for that tender, ledger key `question:{tenant}:{tender}:{n}` for free ones with delta 0); `GET /api/config/public` → `{"costs":{"read":15,...},"free_daily_reads":1,"question_free_per_tender":20}` and `GET /api/config/flags` → `{"flags":{"workbench_ui":bool,"guest_trials":bool,"corrigendum_watch":bool,"boq_analyzer":bool,"prebid_generator":bool,"experimental_ai":bool,"ai_paused":bool,"maintenance_mode":bool}}` (both no auth, `Cache-Control: max-age=30`; frontend query key `['config','flags']`, consumed by PLAN-3 for `workbench_ui`).

- [ ] **Step 1: Write failing tests**

```python
async def test_changed_eligibility_price_applies_to_next_402():
    # set pricing.stage_costs.eligibility=30; tenant balance 25 -> POST compliance check -> 402 required == 30
async def test_paid_stage_rerun_stays_free_after_price_change():
async def test_first_20_questions_free_then_charged():
    # paid read; 20 questions -> balance unchanged; 21st -> balance -1
async def test_company_doc_cap_follows_config():
async def test_public_config_exposes_costs():
async def test_config_flags_returns_all_flags_with_defaults():   # no rows -> workbench_ui False
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement; frontend reads costs from `/api/config/public` (query key `['config','public']`, `staleTime` 30 s), keeping the local fallback only for offline render.
- [ ] **Step 4:** Run backend tests, `npm test`, `npm run build`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(pricing): stage costs, free caps and free questions read from runtime config`

### Task B4: Generic admin config endpoints

**Files:**
- Create: `backend/app/api/admin_config.py`; Modify: `backend/app/main.py`
- Modify: `backend/app/api/admin.py:628-698` (settings endpoints → 410 `use_runtime_config`)
- Test: `backend/tests/test_admin_config_api.py`

**Interfaces:**
- Produces: `GET /api/admin/config?prefix=`, `PUT /api/admin/config/{key}` `{"value","reason"}`, `DELETE /api/admin/config/{key}` `{"reason"}`, `GET /api/admin/config/{key}/history` — shapes in 05 §7.2. Capability per key from `ConfigKey.write_role`. Reason min 10 chars.

- [ ] **Step 1: Write failing tests** — `test_put_config_writes_audit_with_before_and_after`, `test_put_config_requires_reason`, `test_legacy_settings_endpoint_returns_410`, `test_history_lists_versions_newest_first`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(admin): runtime config API with audited history`

### Task B5: Flags, maintenance mode, AI pause

**Files:**
- Create: `backend/app/core/maintenance.py` (middleware); Modify: `backend/app/main.py`
- Modify: `backend/app/api/advanced_ai.py:33-49`, `backend/app/api/trial.py`, `backend/app/api/compliance.py:640-667`, `backend/app/api/generation.py:42-73`, `backend/app/api/tenders.py:210-255` (paid entry points check `flags.ai_paused` before charging)
- Create: `backend/app/api/admin_flags.py`
- Test: `backend/tests/test_flags.py`

**Interfaces:**
- Produces: `MAINTENANCE_ALLOWLIST = ("/api/health", "/api/auth/me", "/api/config/public", "/api/config/flags", "/api/plans/razorpay/webhook", "/api/plans/razorpay/verify-payment", "/api/admin/")`; 503 `{"code":"maintenance","message":"BidBharo is being updated. Try again in a few minutes."}`; 503 `{"code":"ai_paused"}` before any charge; `GET /api/admin/flags`, `PUT /api/admin/flags/{name}` `{"enabled","reason"}`.

- [ ] **Step 1: Write failing tests**

```python
async def test_maintenance_mode_blocks_customer_api():
async def test_maintenance_mode_allows_razorpay_webhook_and_verify():
async def test_ai_paused_returns_503_without_charging():          # balance unchanged, no ledger row
async def test_guest_trials_flag_off_blocks_try():
async def test_experimental_ai_reads_flag_not_env():
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(ops): runtime feature flags, maintenance mode and AI pause kill switch`

### Task B6: AI console v0 and economics v0 (backend)

**Files:**
- Create: `backend/app/api/admin_ai.py`, `backend/app/api/admin_economics.py`; Modify: `backend/app/main.py`
- Modify: `backend/app/services/llm_router.py` (resolve route via `runtime_config` + `ai_profiles.PROFILE_DEFAULTS`; owned jointly with PLAN-1 Task "router reads profiles" — if PLAN-1 has landed it, only consume)
- Test: `backend/tests/test_admin_ai.py`, `backend/tests/test_admin_economics.py`

**Interfaces:**
- Consumes: PLAN-1 `0006_llm_calls` (columns in 05 §5.2), `backend/app/services/ai_profiles.py` (`PROFILE_DEFAULTS`, `ALLOWED_MODELS`, `StageRoute` pydantic model), `llm_router.resolve_route(stage_key: str) -> tuple[StageRoute, str]` (route, source).
- Produces: `GET /api/admin/ai/routes`, `PUT /api/admin/ai/profile`, `PUT|DELETE /api/admin/ai/stages/{stage_key}`, `POST /api/admin/ai/stages/{stage_key}/probe`, `GET /api/admin/ai/providers/health`, `GET /api/admin/economics/summary`, `GET /api/admin/economics/tenants` — shapes in 05 §7.1, §7.2. `STAGE_TO_PRODUCT: dict[str,str]` and `LEDGER_OP_TO_PRODUCT: dict[str,str]` in `admin_economics.py` per 05 §7.2 definitions.

- [ ] **Step 1: Write failing tests**

```python
async def test_profile_switch_changes_next_resolved_route():
    # PUT profile TESTING_FREE -> resolve_route("qa.answer")[0].model == PROFILE_DEFAULTS["TESTING_FREE"]["qa.answer"].model
async def test_stage_override_rejects_unknown_model():             # 422 unknown_model
async def test_stage_override_rejects_llama_3_3_70b():             # not in ALLOWED_MODELS
async def test_reset_stage_returns_to_profile_source():
async def test_economics_maps_stage_keys_and_excludes_dry_runs():
    # llm_calls rows extract.commercial ₹2, qa.answer ₹0.1, one dry_run ₹5 -> by_stage read ai_cost 2.0, question 0.1
async def test_economics_blended_rate_values_bonus_credits_at_zero():
async def test_free_daily_read_counted_as_acquisition_cost():
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Seed `PRODUCTION_BALANCED` exactly as 05 §6.2 if PLAN-1 has not yet created `ai_profiles.py` (then PLAN-1 takes ownership).
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(admin): AI router console and unit economics API`

### Task B7: Jobs monitor v0 and integration events

**Files:**
- Modify: `backend/app/services/jobs.py` (add `async def admin_retry(db, job_id) -> str`, `async def admin_fail(db, job_id, reason: str) -> bool` that runs the kind's `on_failure` hook; refuse healthy running jobs)
- Create: `backend/app/api/admin_ops.py` (jobs + health endpoints); Modify: `backend/app/main.py`
- Modify: `backend/app/services/tender_feed.py:90-126` (`integration_events` row per call, cost ₹0.50 for `search`)
- Test: `backend/tests/test_admin_jobs.py`

**Interfaces:**
- Produces: `GET /api/admin/jobs`, `GET /api/admin/jobs/{id}`, `POST /api/admin/jobs/{id}/retry` (409 `not_failed`), `POST /api/admin/jobs/{id}/fail` (409 `job_healthy`), `GET /api/admin/health` — shapes in 05 §7.5. `async def record_integration(provider: str, operation: str, ok: bool, status_code: int|None, latency_ms: int|None, cost_inr: float = 0, tenant_id=None, error: str|None=None) -> None` in `backend/app/services/integration_events.py` (own session, never raises).

- [ ] **Step 1: Write failing tests**

```python
async def test_admin_fail_job_runs_on_failure_hook_and_refunds_once():
    # queued ingest job with paid read -> admin_fail -> tender error, read refunded; call again -> 409, balance unchanged
async def test_admin_fail_refuses_healthy_running_job():
async def test_admin_retry_requeues_failed_job_only():
async def test_health_reports_queue_depth_and_oldest_age():
async def test_itr_call_writes_integration_event_with_cost():
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(admin): job queue monitor, admin retry/fail with refund hooks, integration events`

### Task B8: Admin screens v0 on the design system

**Files:**
- Create: `src/screens/admin/AdminLayout.jsx`, `AiRouter.jsx`, `Economics.jsx`, `Jobs.jsx`, `Flags.jsx`, `admin.css`; `src/data/admin.js`; `src/data/admin.test.js`
- Modify: `src/services/api.js` (`api.admin.*` methods), `src/App.jsx:152` (nested `/admin/*` routes: new screens + legacy `Admin` at `/admin/legacy`)
- Test: `src/data/admin.test.js`

**Interfaces:**
- Produces: hooks `useAdminRoutes()`, `useSetProfile()`, `useSetStageRoute()`, `useEconomics(range)`, `useAdminJobs(filters)`, `useAdminFlags()`; helper `formatPct(n)`, `withReason(mutation)`. Uses only `src/ui` components; confirm `Dialog` with required reason for every write.

- [ ] **Step 1: Write failing tests** — `test('economics rows sort by margin ascending')`, `test('formatPct renders 83.7%')`, `test('reason shorter than 10 chars blocks submit')`.
- [ ] **Step 2:** Run `npm test`. Expected: FAIL.
- [ ] **Step 3:** Implement screens per 05 §7.1, §7.2, §7.5 layouts.
- [ ] **Step 4:** Run `npm test && npm run lint && npm run build`. Expected: PASS; `grep -c "style={{" src/screens/admin/*.jsx` is 0 except dynamic widths.
- [ ] **Step 5: Commit** `feat(admin-ui): AI router, economics, jobs and flags screens on the design system`

---

## Phase C — S5: email console (consumes PLAN-4 `/api/admin/email/*` and `0014_email_lifecycle`)

PLAN-4 implements `backend/app/api/admin_email.py`: `GET flows`, `PUT flows/{flow_key}`, `GET templates/{flow_key}/preview`, `POST templates/{flow_key}/test-send`, `GET events`, `GET suppressions`, `DELETE suppressions/{email}` (sets `lifted_at`), `POST broadcasts` (Brevo campaign). PLAN-5 does not re-implement them.

### Task C1: Admin hardening of the email API

**Files:**
- Modify: `backend/app/api/admin_email.py` (from PLAN-4): `reason` on flow toggles → `write_admin_audit`; 409 `suppression_locked` within 30 days of `hard_bounce`/`spam`; 48 h per-segment broadcast cooldown read from PLAN-4's `email_campaigns` table; broadcast cooldown (from `admin_audit_log` action `email.broadcast`)
- Modify: `backend/app/api/admin.py:739-770` (email-logs `total` respects filters; OTP masked — masking done in A5)
- Test: `backend/tests/test_admin_email_guards.py`

**Interfaces:**
- Consumes (PLAN-4): `runtime_config` keys `email.automation.<flow_key>`; `lifecycle_sends.status` values `sent`, `skipped_flag`, `skipped_holdout`, `cancelled`; `email_suppressions.lifted_at`.
- Produces: `PUT /api/admin/email/flows/{flow_key}` requires `{"enabled": bool, "reason": str>=10}`; broadcast 409 `cooldown_active`.

- [ ] **Step 1: Write failing tests**

```python
async def test_flow_toggle_requires_reason_and_writes_admin_audit():
async def test_flow_toggle_off_records_skipped_flag_on_next_run():   # lifecycle_sends.status == 'skipped_flag'
async def test_hard_bounce_suppression_locked_30_days():            # DELETE -> 409 suppression_locked
async def test_second_broadcast_same_segment_within_48h_is_409():
async def test_email_logs_total_respects_filter():
```

- [ ] **Step 2:** Run `backend/.venv/bin/pytest backend/tests/test_admin_email_guards.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run with PLAN-4's `test_admin_email*.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(admin): reasons, audit and guardrails on email admin API`

### Task C2: Email console screen

**Files:**
- Create: `src/screens/admin/Email.jsx`; Modify: `src/data/admin.js`, `src/services/api.js`, `src/App.jsx`
- Test: `src/data/admin.test.js`

- [ ] **Step 1:** Add tests `test('broadcast send requires typing audience_count')`, `test('sandbox badge shown when email.sandbox on')`, `test('lifecycle status skipped_holdout labelled Holdout')`. Run `npm test`. Expected: FAIL.
- [ ] **Step 2:** Implement per 05 §7.4 (sub-tabs `/admin/email/:tab` = flows, templates, events, suppressions, broadcasts); preview renders in `<iframe srcdoc sandbox>`; broadcast flow: preview → sandbox test-send → `POST broadcasts` → type `audience_count` to confirm.
- [ ] **Step 3:** Run `npm test && npm run lint && npm run build`. Expected: PASS.
- [ ] **Step 4: Commit** `feat(admin-ui): email console`

---

## Phase D — S6: RBAC, step-up, support ops, full admin UI

### Task D1: Capability enforcement and team management

**Files:**
- Modify: `backend/app/core/security.py` (`require_admin` enforces `CAPABILITIES`), every `backend/app/api/admin*.py` route
- Create: `backend/app/api/admin_team.py`
- Modify: `backend/app/api/auth.py` (`/api/auth/me` returns `admin_role`), `backend/app/core/config.py:163`
- Test: `backend/tests/test_admin_rbac.py`

**Interfaces:**
- Produces: route → capability map `ROUTE_CAPABILITIES` (one entry per admin route, used by the parametrised test); `GET /api/admin/team`, `PUT /api/admin/team/{user_id}` (409 `last_superadmin`).

- [ ] **Step 1: Write failing tests**

```python
@pytest.mark.parametrize("method,path,capability", ROUTE_CAPABILITIES)
async def test_every_admin_route_enforces_its_capability(method, path, capability):
    # for each role not in CAPABILITIES[capability] -> 403 code role_required
async def test_support_cannot_call_any_write_endpoint():
async def test_cannot_demote_last_superadmin():
async def test_admin_emails_bootstrap_only_when_no_superadmin():
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(admin): role capabilities (support/ops/finance/superadmin) and team management`

### Task D2: Step-up (TOTP + email OTP)

**Files:**
- Create: `backend/app/api/admin_stepup.py`, `backend/app/services/admin_stepup.py`
- Modify: `backend/requirements.txt` (`pyotp`; `cryptography` already present via Fernet use — verify, else add)
- Test: `backend/tests/test_admin_stepup.py`

**Interfaces:**
- Produces: `POST /api/admin/step-up/start`, `POST /api/admin/step-up/verify`, `POST /api/admin/totp/enroll`, `POST /api/admin/totp/confirm`; step-up JWT claim `su=True`, 600 s, bound to `sub` and `tv`; header `X-Admin-Step-Up`; 401 `{"code":"step_up_required"}`; Redis/in-memory key `admin-stepup:{user_id}` (5 min, 5 attempts, `hmac.compare_digest`).

- [ ] **Step 1: Write failing tests** — `test_money_write_without_step_up_is_401`, `test_step_up_token_expires_after_10_minutes`, `test_step_up_token_invalid_after_force_signout` (token_version bump), `test_totp_code_verifies`, `test_email_code_five_wrong_attempts_locks`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement; mark `step_up=True` on credits adjust, ledger repair, refunds, all `pricing.*`, `ai.*`, `billing.seller`, `email.sandbox`, `flags.maintenance_mode`, `flags.ai_paused`, broadcast send, suppression lift, team changes.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(admin): step-up re-authentication with TOTP and email fallback`

### Task D3: Support ops API

**Files:**
- Modify: `backend/app/api/admin.py:204-376` (tenant search rebuild, dossier v2), add tender read-only view, force sign-out, notes, refunds
- Create: `backend/app/services/pii_mask.py`
- Test: `backend/tests/test_admin_support.py`

**Interfaces:**
- Produces: `mask_email(s) -> str` (`owner@shreeinfra.in` → `o***@s***.in`), `mask_gstin(s)` (`07AAB•••••••1Z5`), `mask_pan(s)`, `band_inr(n) -> str`; endpoints and shapes in 05 §7.3; `POST /api/admin/users/{id}/force-signout` increments `users.token_version`.

- [ ] **Step 1: Write failing tests**

```python
async def test_support_dossier_masks_pii():
    # response JSON string contains no '@shreeinfra.in', no raw GSTIN/PAN
async def test_unmasked_dossier_requires_ops_and_writes_pii_read():
async def test_tenant_search_finds_by_gstin_in_one_query():       # assert query count <= 3 via SQLAlchemy event counter
async def test_tenant_with_two_users_does_not_crash_search():
async def test_force_signout_invalidates_existing_token():        # old token -> 401 on /api/auth/me
async def test_admin_refund_uses_credits_refund_once():
async def test_tender_support_view_returns_no_document_text():
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(admin): masked support view, tenant search, force sign-out, refunds`

### Task D4: Full admin UI rebuild; delete legacy

**Files:**
- Create: `src/screens/admin/Overview.jsx`, `Tenants.jsx`, `TenantDetail.jsx`, `Prompts.jsx`, `DryRuns.jsx`, `Health.jsx`, `Audit.jsx`, `Team.jsx`, `StepUpDialog.jsx`
- Delete: `src/pages/Admin.jsx`, `src/components/admin/*.jsx`, legacy aliases `src/ui/tokens.css:97-123`
- Modify: `src/App.jsx`, `src/app/AppShell.jsx:94, 119` (gate on `user.admin_role`; admin link in account menu), `src/services/api.js` (step-up retry wrapper: on 401 `step_up_required` open `StepUpDialog`, then replay once)
- Test: `src/data/admin.test.js`; Playwright `e2e/admin.spec.js` (PLAN-3 harness)

- [ ] **Step 1:** Tests: `test('step-up wrapper replays request once after verify')`, `test('masked email displayed as given')`; Playwright `admin overview loads`, `adjust credits dialog requires reason and step-up`, `flag toggle shows audit row`. Run. Expected: FAIL.
- [ ] **Step 2:** Implement per 05 §7, §9; no fake fallbacks; `ErrorState` on fetch errors; tables become stacked cards below 1024 px.
- [ ] **Step 3:** Run `npm test && npm run lint && npm run build` and the Playwright smoke. Expected: PASS; `grep -rn "ADMIN_EMAILS" src/` returns nothing.
- [ ] **Step 4: Commit** `feat(admin-ui): full control center on the design system; remove legacy admin`

### Task D5: Prompt registry and dry-runs (API + job)

**Files:**
- Modify: `backend/app/api/admin_ai.py` (prompts, diff, active version, dry-runs)
- Modify: `backend/app/services/jobs.py` (register `ai_dry_run`, `ai_eval_run`)
- Test: `backend/tests/test_admin_dry_runs.py`

**Interfaces:**
- Consumes (PLAN-1): prompt files `backend/app/prompts/<stage_key>/v<N>.md`; `prompts.list_versions(stage_key) -> list[str]`; `prompts.load(stage_key, version) -> PromptTemplate`; `pipeline.run_read(tender_id, *, persist: bool, dry_run_id: uuid.UUID|None, route_overrides: dict|None, prompt_overrides: dict|None) -> ReadResult`; `evals.run_eval(variant: dict, case_ids: list[str]|None) -> EvalReport`.
- Produces: endpoints in 05 §7.1; `estimate_dry_run_cost(tender_id, stages, variant) -> float`.

- [ ] **Step 1: Write failing tests** — `test_dry_run_writes_no_tender_rows_and_no_ledger`, `test_dry_run_above_50_inr_requires_confirm_cost`, `test_prompt_diff_returns_unified_diff`, `test_switch_active_prompt_rejects_unshipped_version`, `test_dry_run_on_customer_tender_writes_pii_read`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(admin): prompt versions, diff and side-by-side dry-runs`

---

## Phase E — S7: pricing v2, credit validity, GST invoices

### Task E1: Migration `0015_pricing_v2` and pack v2 seed

**Files:**
- Create: `backend/alembic/versions/0015_pricing_v2.py` (down_revision `0014_email_lifecycle`)
- Modify: `backend/app/core/schema_patches.py`, `backend/app/models/models.py` (`SubscriptionPlan.price_paise`, `bonus_credits`, `pack_version`, `is_legacy`; `PaymentOrder.pack_version`, `buyer_state_code`; `InvoiceSeries`, `Invoice`)
- Modify: `backend/app/api/plans.py:54-112, 429-462` (code fallbacks = v2 packs)
- Test: `backend/tests/test_pricing_v2.py`

**Interfaces:**
- Produces: DDL as 05 §5.5; seed (idempotent `INSERT ... ON CONFLICT (id) DO NOTHING`) packs `single_tender` ₹249 → 100 credits, `bidder` ₹1,199 → 600, `active` ₹2,999 → 1,800, `consultant` ₹6,999 → 5,000 (GST-inclusive, `price_paise` 24900 / 119900 / 299900 / 699900, `pack_version` 2); existing packs `is_legacy = true, is_active = false`.

- [ ] **Step 1: Write failing tests** — `test_v2_packs_seeded_with_paise_prices`, `test_legacy_packs_not_purchasable`, `test_create_order_uses_price_paise`.
- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run with `test_razorpay_endpoints.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(pricing): 0015 pricing v2 packs in paise`

### Task E2: Sequential GST invoices

**Files:**
- Create: `backend/app/services/invoices.py`
- Modify: `backend/app/api/plans.py:761-785, 846-930, 1015-1040` (issue invoice when an order becomes paid, in the same transaction; serve stored invoice)
- Modify: `src/screens/Billing.jsx:250-330` (tax rows from stored invoice; IGST row)
- Test: `backend/tests/test_invoices.py`

**Interfaces:**
- Produces: `def financial_year(d: date) -> str` (`date(2026,12,15)` → `"26-27"`, `date(2027,3,31)` → `"26-27"`, `date(2027,4,1)` → `"27-28"`); `async def issue_invoice(db, order: PaymentOrder) -> Invoice` (idempotent per order; `invoice_no = f"BB/{fy}/{seq:06d}"`; `tax_type = "CGST_SGST"` when buyer state code == `billing.seller.state_code` else `"IGST"`; buyer state from GSTIN first two digits, else `buyer_state_code`, else seller state); `GET /api/plans/invoice/{invoice_no}` returns the stored row (404 otherwise).

- [ ] **Step 1: Write failing tests**

```python
def test_financial_year_boundaries(): ...
async def test_invoice_numbers_consecutive_under_concurrency():
    # 20 concurrent paid orders -> seqs == set(range(1, 21)) for the FY
async def test_inter_state_buyer_gets_igst():
async def test_intra_state_buyer_gets_cgst_sgst_split():
async def test_invoice_issued_once_when_webhook_and_verify_both_fire():
async def test_invoice_no_at_most_16_chars():
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement. Seller details come from `billing.seller` (superadmin sets real legal name, GSTIN, state code, address). **Before go-live, get a CA to confirm SAC code (code uses `998313`, `plans.py:899`), GSTIN and place-of-supply rules; record sign-off in the PR description.**
- [ ] **Step 4:** Run. Expected: PASS.
- [ ] **Step 5: Commit** `feat(billing): sequential per-FY GST invoices with IGST/CGST+SGST`

### Task E3: 12-month credit validity job

**Files:**
- Create: `backend/app/services/credit_expiry.py`
- Modify: `backend/app/services/credits.py` (expiry is a ledger write, so the function lives here and `credit_expiry.py` only schedules), `backend/app/services/jobs.py`, `backend/app/services/scheduler.py`, purchase/grant sites set `expires_at = paid_at + pricing.credit_validity_days`
- Test: `backend/tests/test_credit_expiry.py`

**Interfaces:**
- Produces: `async def expire_credits(db, tenant_id: uuid.UUID, now: datetime) -> int` in `credits.py` — FIFO: allocate net consumption (all debits minus refunds) to grants oldest-first; any grant with `expires_at <= now` that keeps an unallocated remainder expires that remainder via a ledger row `operation_type='credit_expiry'`, `credits_delta = -remainder` (never below current balance), key `expiry:{grant_ledger_id}`; returns credits expired. Job kind `credit_expiry`, daily 03:00 IST, dedupe `credit-expiry:YYYY-MM-DD`. A reminder notification at 30 and 7 days before expiry (PLAN-4 flow `low_credits` copy variant).

- [ ] **Step 1: Write failing tests**

```python
async def test_unused_grant_expires_after_validity():            # +100 granted 366 d ago, 0 used -> expires 100
async def test_fifo_consumption_protects_newer_grant():          # +100 old (expired), +100 new (valid); used 120 -> old fully consumed, expired 0, balance 80
async def test_partial_old_grant_expires_remainder_only():       # +100 old, used 30 -> expire 70
async def test_expiry_is_idempotent():
async def test_ledger_equals_balance_after_expiry():
```

- [ ] **Step 2:** Run. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run with `test_ledger_reconcile.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(credits): enforce 12-month credit validity with FIFO expiry`

---

## Self-review checklist (done while writing)

- Spec coverage: §2 bugs → A1–A5; §5 tables → A1, B1, E1 (0014 tables consumed from PLAN-4); §6 runtime config → B2–B5; §7.1 → B6, D5; §7.2 → A3, B3, B4, B6; §7.3 → D3; §7.4 → C1, C2 (API from PLAN-4); §7.5 → B5, B7; §7.6 → B1, D1, D2; §8 → A5, E3; §9 → B8, D4; §11 gates → each phase's last task.
- Cross-plan contracts consumed: PLAN-1 (`0006_llm_calls` columns, `ai_profiles.py`, `resolve_route`, prompts loader, `pipeline.run_read(persist=False)`, `evals.run_eval`), PLAN-4 (`0014` tables, `/api/admin/email/*` router, `lifecycle_sends` statuses), PLAN-3 (Playwright harness).
