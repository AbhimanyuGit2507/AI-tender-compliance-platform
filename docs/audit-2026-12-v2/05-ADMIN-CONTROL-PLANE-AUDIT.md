# 05 — Admin Control Plane: Audit and Deep Admin Control Center Design

**Date:** 2026-12-15 · **Branch:** `ui-ux-rework` (working tree incl. uncommitted work) · **Method:** full read of `backend/app/api/admin.py`, `backend/app/services/credits.py`, `backend/app/api/plans.py`, `backend/app/core/security.py`, `backend/app/services/audit_service.py`, `backend/app/services/jobs.py`, `backend/app/models/models.py`, `src/pages/Admin.jsx`, `src/components/admin/*.jsx`; key lines re-verified by hand. Paths are relative to the repo root; `be/` = `backend/app/`.

**Plan that implements this:** [`plans/PLAN-5-ADMIN-CONTROL-PLANE.md`](plans/PLAN-5-ADMIN-CONTROL-PLANE.md). Shared names (migrations, config keys, roles, stage keys, flow keys) follow the contracts in [`plans/MASTER-EXECUTION-ROADMAP.md`](plans/MASTER-EXECUTION-ROADMAP.md).

---

## 0. Verdict

**Admin control plane today: 3 / 10.**

The admin area has real, working pieces: tenant search, credit grants with a written reason, live pack CRUD that checkout actually uses, and readable audit and email logs. But half of what the screen shows is either **placebo** (settings saved to a table that no code reads) or **invented** (a hard-coded model name and an "85%+ margin" banner). The one money-moving endpoint, the credit adjustment, **breaks ledger integrity** on every over-deduction and can **lose a concurrent charge**. Nothing the founder needs during an incident is controllable without a redeploy: model choice, stage prices, free caps, email automations, feature flags, maintenance mode. There is no job monitor, no AI cost view, no refund view, no RBAC, and no test touches `/api/admin`.

| Sub-area | Score | One line |
|---|---|---|
| Backend admin API (`be/api/admin.py`) | 3 | Real CRUD, but the credit endpoint corrupts the ledger, settings are write-only, metrics mislabel, no tests |
| Admin auth / RBAC / audit | 3 | DB-role check is correct; no role tiers, no step-up, audit log mutable and silently skippable, no IP/UA |
| Runtime control (no redeploy) | 1 | Only packs are editable live; everything else is env or code |
| Unit economics visibility | 2 | Revenue is real; AI cost is recorded for Q&A only; margin banner is invented |
| Support operations | 2 | Dossier view is broken (wrong field names); no jobs, refunds, payments or force sign-out |
| Admin UI (`src/pages/Admin.jsx`, `src/components/admin/*`) | 3 | Outside the design system (309 inline style objects), placebo tabs, fake fallbacks, no confirms |

**Target after PLAN-5: 9 / 10** (section 12).

---

## 1. What the founder needs from an admin plane (the bar)

A solo founder running a pay-per-stage AI product needs to answer five questions in under a minute, without SSH or a redeploy:

1. **Is the product working right now?** Jobs stuck or failing, providers rate-limiting, email bouncing, feed down.
2. **Am I making or losing money per tender?** AI cost vs credits burned vs cash collected, by stage, model and tenant.
3. **Can I change behaviour safely right now?** Switch model profile, pause a broken feature, change a price, turn off an email flow, with an audit trail.
4. **Can I help this customer?** See their tenders, failed jobs, refunds, payments and emails; fix their wallet correctly; sign them out.
5. **Can I prove what happened?** Every money and config change attributable, tamper-evident, with before and after.

The current admin answers question 2 partially (revenue only) and question 4 partially (tenant list, broken dossier). The rest is missing.

---

## 2. Backend audit: `backend/app/api/admin.py`

### 2.1 Authentication and authorisation

- `require_admin_user` (`be/core/security.py:180-205`) re-reads the user from the DB and accepts `users.role in ('admin','superadmin')` or a **verified**, non-anonymous email in `ADMIN_EMAILS`. The JWT role claim is never trusted alone. **This part is correct.**
- Tenant suspension and `token_version` are enforced first via `_check_session` (`be/core/security.py:96-113`).
- `ADMIN_EMAILS` defaults to a real Gmail address (`be/core/config.py:163`). A fresh deploy without the env var silently makes that mailbox an admin.
- No role tiers: `admin` and `superadmin` are identical. No scopes, no step-up re-authentication for money moves, no MFA.
- No code path ever sets `role='admin'`; it is SQL-only. No admin-user management endpoint.
- `require_role` (`be/core/security.py:156-165`) trusts the JWT claim, but nothing uses it. Delete it so nobody does.
- Zero backend tests touch `/api/admin/*` (grep of `backend/tests/`).

### 2.2 Endpoint inventory

All routes use `Depends(require_admin_user)`; router prefix `/api/admin` (`be/api/admin.py:40`), mounted at `be/main.py:248`.

| Method | Path | Line | What it does | Findings |
|---|---|---|---|---|
| GET | `/api/admin/metrics` | `admin.py:80` | KPIs | Mislabelled counts (2.4) |
| GET | `/api/admin/tenants` | `admin.py:204` | Paginated tenant search | N+1 (2 queries per tenant); docstring promises GSTIN search, not implemented; `scalar_one_or_none()` on users (`admin.py:254-255`) **raises once a tenant has >1 user** (blocks team workspaces, 0016) |
| GET | `/api/admin/tenants/{id}` | `admin.py:285` | Dossier: users, facts, last 20 tenders, last 25 ledger rows | Not audited although it reads PII; response keys don't match the UI (2.5) |
| POST | `/api/admin/tenants/{id}/credits` | `admin.py:379` | Grant/deduct | **Clamp bug + lost update + no idempotency** (2.3) |
| PATCH | `/api/admin/tenants/{id}/status` | `admin.py:428` | Suspend/reactivate | `reason` optional (`admin.py:50-52`) |
| PATCH | `/api/admin/tenants/{id}/plan` | `admin.py:466` | Set `plan_tier` free text | Cosmetic label; drives the "Paying" metric, so an admin can inflate it |
| GET | `/api/admin/plans` | `admin.py:505` | List DB packs | — |
| PUT | `/api/admin/plans/{plan_id}` | `admin.py:539` | Upsert pack (creates if missing) | Live in checkout; see 2.6 |
| POST | `/api/admin/plans` | `admin.py:585` | Create pack | `price_inr` `ge=0` (`admin.py:64`) allows ₹0 |
| GET | `/api/admin/settings` | `admin.py:628` | Read `system_settings` | Table read by nothing else |
| PUT | `/api/admin/settings/{key}` | `admin.py:651` | Upsert any key/JSON | **Placebo** (2.7) |
| GET | `/api/admin/audit-logs` | `admin.py:700` | Audit log, `action LIKE` | `total` ignores the filter (`admin.py:715`) |
| GET | `/api/admin/email-logs` | `admin.py:739` | Brevo log | `total` ignores the filter (`admin.py:757`); **exposes live OTP codes** in `subject` (`admin.py:751-769`; subject format `email_service.py:379`) |
| POST | `/api/plans/top-up` | `plans.py:201` | Second admin credit path | Locks the row, writes `admin_topup` with a 90-day `expires_at` that nothing enforces; not used by the UI |

### 2.3 The credit adjustment endpoint (`admin.py:379-425`)

Current code (verified):

```python
t_res = await db.execute(select(Tenant).where(Tenant.id == tenant_id))      # admin.py:389, no FOR UPDATE
tenant = t_res.scalar_one_or_none()
...
tenant.credit_balance = max(0, tenant.credit_balance + body.delta)          # admin.py:394, CLAMPED
ledger_entry = CreditLedgerEntry(
    operation_type="admin_grant" if body.delta > 0 else "admin_deduct",
    credits_delta=body.delta,                                               # admin.py:401, UNCLAMPED
    idempotency_key=f"adm-{uuid.uuid4().hex[:12]}",                          # admin.py:402, random
)
```

#### Bug 1 — clamped balance, unclamped ledger (worked example)

Tenant history before the admin action:

| # | Ledger row | `credits_delta` | Real balance after |
|---|---|---|---|
| 1 | `signup_bonus` | +25 | 25 |
| 2 | `razorpay_purchase` (₹199 pack) | +100 | 125 |
| 3 | `stage1_screening` (read) | −15 | 110 |
| 4 | `stage2_eligibility` | −25 | 85 |
| 5 | `stage3_compile` | −60 | 25 |
| 6 | `razorpay_purchase` small top-up | +5 | 30 |

`tenants.credit_balance = 30` and `SUM(credits_delta) = 30`. Consistent.

Admin deducts 100 (for example, reversing a disputed purchase):

- Wallet: `max(0, 30 − 100) = 0`. The customer actually lost **30**.
- Ledger row 7: `admin_deduct`, `credits_delta = −100`.
- `SUM(credits_delta) = −70`, balance `= 0`. **Ledger and wallet now disagree by 70, permanently.**

Customer-visible damage: `ledger_page` derives each row's `balance_after` by walking back from the current balance and subtracting newer deltas (`be/services/credits.py:339-360`). It assumes `SUM(ledger) == balance`. After row 7 the Billing history shows:

| # | Row | Displayed balance after | True balance after |
|---|---|---|---|
| 7 | admin_deduct −100 | 0 | 0 |
| 6 | top-up +5 | **100** | 30 |
| 5 | bid file −60 | **95** | 25 |
| 1 | signup +25 | **95** | 25 |

Every older row is **70 too high**. A customer who reads their statement sees money "vanish". The admin "credits burned" metric (`admin.py:143-148`) is also overstated by 70.

#### Bug 2 — lost update against a concurrent charge

`charge()` debits with an atomic SQL `UPDATE ... SET credit_balance = credit_balance - :cost WHERE credit_balance >= :cost` (`be/services/credits.py:154-166`). The admin endpoint reads the row without a lock, computes in Python and flushes an **absolute** value:

| t | Admin request | Customer request |
|---|---|---|
| t0 | `SELECT` tenant → balance 30 | — |
| t1 | — | `charge(eligibility)`: SQL UPDATE 30→5, ledger −25, COMMIT |
| t2 | `balance = max(0, 30 + 50) = 80`; flush writes **80** | — |
| t3 | ledger +50, COMMIT | — |

The true balance is 5 + 50 = **55**. The wallet says **80**. The customer received a free eligibility check, and the ledger is off by 25. `/api/plans/top-up` (`plans.py:216`) and the Razorpay paths lock the row; only this endpoint does not.

#### Other defects in the same endpoint

- `delta = 0` is accepted and writes a zero `admin_deduct` row.
- No magnitude bound. `/plans/top-up` caps at 100 000 (`plans.py:212`); this endpoint has no cap.
- The idempotency key is random per request (`admin.py:402`). A double-click double-grants.
- `reason` goes to `audit_logs` only. The ledger row has no reason, so the customer's statement shows an unexplained "admin_deduct". `ledger_page` exposes reasons only for refunds (`credits.py:357`).
- The audit call passes no `request=`, so IP and user agent are null (`admin.py:407-415`).
- The response says "Cr" for credits (`admin.py:424`), colliding with ₹ crore.
- `CLAUDE.md` says every credit change lives in `be/services/credits.py`. This one lives in the API layer.

#### Correct behaviour (implemented in PLAN-5 Task A2)

1. Move the logic to `credits.admin_adjust(...)` in `be/services/credits.py`.
2. Lock with an atomic conditional SQL update: `UPDATE tenants SET credit_balance = credit_balance + :delta WHERE id = :id AND credit_balance + :delta >= 0 RETURNING credit_balance`. No row means the deduction exceeds the balance: return **409** `{"code":"insufficient_balance","available":30,"requested":-100}`. **Reject, never clamp.** The admin then deducts 30 on purpose.
3. Ledger row with `credits_delta = delta` (always the applied amount), `reason`, `actor_user_id`, and `idempotency_key = "adm:{tenant_id}:{client_key}"` from a client-supplied key. A replay returns the original result with HTTP 200.
4. Bound `1 <= |delta| <= 100000`.
5. Write `admin_audit_log` with `before = {balance: 30}`, `after = {balance: 0}`, reason, IP, UA, step-up flag, in the same transaction. If the audit write fails, the whole action fails.
6. `CHECK (credit_balance >= 0)` on `tenants` so no future path can go negative.
7. Nightly reconciliation (section 7.2.4) to catch any path that diverges.
8. Retire `/api/plans/top-up` (410 `use_admin_credits`) so there is one admin credit path.

### 2.4 `/api/admin/metrics` (`admin.py:80-202`): what is real, what is not

| Metric | Source | Verdict |
|---|---|---|
| Gross revenue, paid orders | `payment_orders` with `status='paid'` and `mode != 'demo'` (`admin.py:105-111`) | **Real.** Includes GST (amount is GST-inclusive). Label it "incl. GST". |
| Revenue last 30 days | same, `paid_at >= now-30d` (`admin.py:112-115`) | Real, but the UI calls it "MRR". This is not a subscription business. Rename "Revenue (30 d)". |
| Total / active tenants | `count(tenants)` (`admin.py:92-98`) | Inflated: includes anonymous guest tenants created by `/try` (`be/api/auth.py:638`, `be/api/trial.py:241`) |
| Paying tenants | `plan_tier != 'free'` (`admin.py:100-103`) | **Misleading.** `plan_tier` is a free-text label the admin can set (`admin.py:466`). Use "tenants with ≥1 paid non-demo order". |
| "Stage 1" count | `count(tenders)` (`admin.py:131`) | Wrong: counts every tender including failed reads |
| "Stage 2" count | tenders with `status='ready'` (`admin.py:121-122`) | Wrong: `ready` means "read finished", not "eligibility run" |
| "Stage 3" count | distinct tenders with generated docs (`admin.py:125-127`) | Approximately right |
| Pipeline value | `SUM(estimated_value_inr)` over all tenants (`admin.py:133-137`) | Vanity number; also inherits the crore mis-scaling of `<50,000` values (`be/services/ingestion.py:136-137`) |
| Credits minted | `SUM(delta > 0)` (`admin.py:139-143`) | Inflated by refund rows |
| Credits burned | `SUM(delta < 0)` (`admin.py:144-148`) | Inflated by later-refunded debits and by the clamp bug |
| Liability | `SUM(tenants.credit_balance)` (`admin.py:150-151`) | Real (credits). Needs an INR value: credits × blended ₹/credit. |
| Tokens, LLM cost | `SUM(input_tokens + output_tokens)`, `SUM(cost_inr)` on `delta <= 0` (`admin.py:153-161`) | **Near-fiction.** Tokens are never written (always 0). `cost_inr` is written only on Q&A rows (`be/api/rag.py:80-86`). Extraction, OCR, bid file, final check, corrigendum and company docs are not recorded. Groq calls are priced at Gemini-Flash rates (`be/core/config.py:119-124`). |
| Gross software margin | `(revenue − llm_cost) / revenue` (`admin.py:162-164`) | Mathematically fine, but the cost input is missing ~90% of spend, so it always reads ~99% |

### 2.5 Tenant dossier (`admin.py:285-376`) vs the UI

Backend returns (verified, `admin.py:343-375`): `vault_facts[].key`, `vault_facts[].value`, `ledger[]`, `ledger[].delta`.

UI reads (verified, `src/components/admin/AdminModals.jsx:210-216, 258-277`): `vault_facts[].fact_key`, `fact.raw_value`, `credit_ledger`, `entry.credits_delta`.

Result: **the ledger section is always empty and every vault fact renders with a blank key and value.** `users[]` is returned but never displayed. The dossier read is not audited although it returns emails, GSTIN, PAN and financials.

### 2.6 Pack CRUD (`admin.py:505-625`, `be/api/plans.py`)

- `_normalize_pack_credits` (`plans.py:115-117`) multiplies any DB pack with `credits < 100` by 100. An admin who creates a 50-credit pack sells **5 000** credits.
- Retired code packs stay purchasable: `_resolve_plan_pack` falls back to `PACK_CONFIG` when no DB row has that id (`plans.py:462`), so `growth_pack` at ₹499 remains buyable after an admin replaces the DB packs.
- `price_inr` may be 0 (`admin.py:64`). Razorpay rejects 0-paise orders (502); demo mode grants a free pack.
- Money is `Float` (`SubscriptionPlan.price_inr`, `be/models/models.py:621`).
- Pack feature copy promises things that are not built ("Multi-User Team Workspaces", "Dedicated Account Manager", "Unlimited Pre-Bid Query Auto-Drafting", `plans.py:84-110`).
- Pack upserts are audited with the new value only (`admin.py:567`, `:612`), no before-value.

### 2.7 Settings: a placebo control panel

`PUT /api/admin/settings/{key}` (`admin.py:651-698`) upserts any key into `system_settings` (`be/models/models.py:600-608`). **Nothing outside `admin.py` and the model reads that table** (grep for `SystemSetting`). The UI uses it for:

- Stage costs (`AdminEconomicsTab.jsx`). Real costs are hard-coded at `be/services/credits.py:31-38`.
- Provider, model, temperature, `allow_guest_trials`, `brevo_live_email`, `strict_gstin_check`, `maintenance_mode` (`AdminGovernanceTab.jsx:93-116`, labelled "Live runtime feature flags").

An admin who flips `maintenance_mode` during an incident believes the site is in maintenance. It is not. **A placebo kill switch is worse than none.** Phase A hides these tabs; Phase B replaces them with `runtime_config`, which the code actually reads.

### 2.8 Audit logging (`be/services/audit_service.py:35-89`)

- Writes `audit_logs` (`be/models/models.py:546-565`) in the caller's transaction. "Immutable" only by docstring: no trigger, no `REVOKE`, the table is mutable.
- Failures are swallowed (`audit_service.py:87-89`): the admin action proceeds unaudited.
- Admin endpoints never pass `request=`, so `ip` and `user_agent` are null for every admin action.
- No before-values except plan tier (`admin.py:490`). Settings audit stores only the new value (`admin.py:684`).
- Reads of PII (dossier, tenant list) are not audited.
- Audited today: `admin.credit_adjustment`, `admin.tenant_status_change`, `admin.plan_tier_change`, `admin.plan_updated`, `admin.plan_created`, `admin.setting_updated`, plus top-up and payment events in `plans.py`. Not audited: refunds, stage charges via the normal endpoints, job failures.
- Customer events and admin events share one table and one `action` namespace. Admin actions need their own append-only table.

### 2.9 Runtime control: everything needs a redeploy

| Control | Where it lives today | Needed at runtime? |
|---|---|---|
| Stage prices 15/25/60/1 | `be/services/credits.py:31-38`; frontend fallback `src/data/tender.js:14` | Yes (price tests, promotions) |
| One free read per IST day | `credits.py:76-77, 149` | Yes |
| Company doc reads 30/day | `be/core/config.py:66` | Yes |
| Signup bonus 25 | `config.py:127` (granted before email verification, `be/api/auth.py:160-191`) | Yes |
| Guest trial window/size | `be/api/trial.py:26-27` | Yes |
| LLM provider / models / tiers (prod default Groq `llama-3.3-70b-versatile` left self-serve 16 Aug 2026) | `config.py:77-101`; router caches settings in a singleton (`be/services/llm_router.py:89-95, 853-860`); `get_settings()` is `lru_cache` (`config.py:188-190`) | **Yes, critical** (429 storms, model retirements) |
| LLM cost rates | `config.py:119-124`, `llm_router.py:439-462` | Yes (and must be correct) |
| Experimental AI flag | `config.py:64` | Yes |
| Scheduler on/off | `config.py:55` | Yes |
| Demo checkout | `config.py:135`; `app_env` default `development` (`config.py:23`) | No: must be impossible in prod |
| Brevo sender/key | `config.py:155-158`; no kill switch | Sender yes (runtime); key no (secret) |
| Digest/reminder hour | `config.py:56-57` | Yes |
| Rate limits | hard-coded 20/min (`be/main.py:175`); `rate_limit_per_minute` unused (`config.py:148-149`) | Yes |
| Admin emails | `config.py:163` + bundle list `src/pages/Admin.jsx:27-32` | Roles in DB instead |
| Maintenance mode | does not exist | **Yes** |

### 2.10 Missing capabilities (none of these exist)

Jobs/queue view and retry; payment orders and reconciliation; refunds view; per-tenant AI cost; ledger repair and reconciliation; force sign-out; support-safe masked view; provider health and 429 counters; ITR feed health and spend; email flow toggles, template preview, bounce/suppression view; prompt versions; dry-run and A/B evaluation; admin user and role management.

---

## 3. Admin UI audit (`src/pages/Admin.jsx`, `src/components/admin/*`)

Tabs are defined at `src/pages/Admin.jsx:552-557`; the tab state is not in the URL (`Admin.jsx:38`).

| Tab | File | Score | Real | Placebo | Invented / wrong |
|---|---|---|---|---|---|
| Overview & Unit Economics | `AdminOverviewTab.jsx` | **3** | Gross revenue, 30-day revenue, paid orders, liability | — | "Primary Model: Llama 3.3 70B (Groq)" hard-coded (`AdminOverviewTab.jsx:188`); "~₹3.40 LLM compute cost … 85%+ margin" banner hard-coded (`:210`); stage cost labels hard-coded (`:115-129`); "MRR" label; "Paying" from editable `plan_tier`; "Tokens processed" always 0; a metrics error renders ₹0.00 everywhere (`:24, :40`) |
| Customer CRM | `AdminCustomersTab.jsx`, `AdminModals.jsx` | **3** | Tenant list, search, suspend toggle, credit modal with mandatory reason (`AdminModals.jsx:88, 118`) | "paid" filter not supported by backend | Dossier ledger always empty and facts blank (2.5); plan select hard-coded to 4 tiers (`AdminCustomersTab.jsx:154-157`) and fires immediately with no confirm; suspend is one click with an empty reason (`Admin.jsx:313-321`); credit modal hits the clamping endpoint |
| Plans & Pricing Engine | `AdminPlansTab.jsx` | **5** | Real DB CRUD, live in checkout | — | On fetch error, **three fake plans are injected** (`Admin.jsx:164-217`) and can be saved over real ones |
| Credit Economics & Stages | `AdminEconomicsTab.jsx` | **1** | — | Stage costs and guest-trial settings saved to `system_settings`, never read | Shows defaults when the fetch fails, and Save then overwrites stored values with defaults (`Admin.jsx:72-93, 264-265`) |
| Governance & AI Router | `AdminGovernanceTab.jsx` | **1** | — | Provider, model, temperature, guest trials, Brevo live email, strict GSTIN, maintenance mode (`:93-116`), all placebo | "Live runtime feature flags" heading (`:93`) is false |
| Audit Trail & Brevo Logs | `AdminLogsTab.jsx` | **5** | Real audit and email logs, search | — | Totals ignore filters; OTP codes visible; tables clipped on mobile (`:68-118`) |
| Shell and access | `Admin.jsx` | **3** | Lazy chunk (`src/App.jsx:25`), per-tab fetch (`Admin.jsx:295-300`) | — | `ADMIN_EMAILS` shipped in the JS bundle (`Admin.jsx:27-32`); `superadmin` role sees the nav link (`src/app/AppShell.jsx:94`) but is denied by `Admin.jsx:409`; own toast (`:104-110`) and modals without `role="dialog"`, Esc or focus trap (`AdminModals.jsx:26-42`); 309 inline `style={{` objects, 41 hex and 26 rgba values; copy "Executive Admin Control Center", "ENTERPRISE OPS" (`Admin.jsx:491-493`) |

---

## 4. Design principles for the Deep Admin Control Center

1. **Every control the UI shows is read by the code.** No placebo. Each runtime key has one reader, named in its schema entry, and a test proving the reader honours it.
2. **Config in the DB, secrets in env.** API keys, DB URL and JWT secret never enter `runtime_config`. Model ids, prices, caps, flags and flow toggles do.
3. **Code ships safe defaults.** If the DB is unreachable, the last good cache is used; with no cache, the code defaults. A missing key never crashes a request.
4. **Money and config writes are two-step.** Role check, reason (≥10 chars), step-up within 10 minutes, then an append-only audit row with before/after in the same transaction. If the audit row fails, the change fails.
5. **Prompts change through code review.** Prompt text lives in versioned files in the repo. The admin console can only switch the active version among shipped versions and diff them. No free-text prompt editing in production.
6. **Dry-runs never touch customer data or wallets.** They write to `ai_dry_runs` and `llm_calls` with a `dry_run_id`; never to tenant tables or the ledger.
7. **Support sees masked data by default.** Unmasked PII views require a higher role and write a `pii.read` audit row.
8. **No impersonation.** Support views are read-only projections. "Log in as customer" is deliberately not built.
9. **Admin UI uses `src/ui` only.** Same tokens, Dialog/Sheet/Menu/Toast/TabList as the product, URL-addressable screens.

---

## 5. Data model

Migrations follow the shared numbering: `0005_ledger_integrity` (S0), `0006_llm_calls` (PLAN-1, S1), `0007_runtime_config_admin_audit` (S1), `0014_email_lifecycle` (PLAN-4, S5), `0015_pricing_v2` (S7). Each statement is idempotent and mirrored in `DEV_SCHEMA_PATCHES` (`be/core/schema_patches.py`), per `CLAUDE.md`.

### 5.1 `0005_ledger_integrity` (PLAN-5, S0)

```sql
-- 1. Ledger metadata (reason no longer overloaded into model_id)
ALTER TABLE credit_ledger_and_ai_runs ADD COLUMN IF NOT EXISTS reason TEXT NULL;
ALTER TABLE credit_ledger_and_ai_runs ADD COLUMN IF NOT EXISTS actor_user_id UUID NULL;

-- 2. Repair already-diverged tenants: the wallet balance is what was enforced, so the ledger is corrected to it
INSERT INTO credit_ledger_and_ai_runs (id, tenant_id, operation_type, credits_delta, idempotency_key, reason, created_at)
SELECT gen_random_uuid(), t.id, 'ledger_repair',
       t.credit_balance - COALESCE(s.total, 0),
       'repair:0005:' || t.id::text,
       'Migration 0005: align ledger with wallet after admin clamp bug', now()
FROM tenants t
LEFT JOIN (SELECT tenant_id, SUM(credits_delta) AS total FROM credit_ledger_and_ai_runs GROUP BY tenant_id) s
       ON s.tenant_id = t.id
WHERE t.credit_balance <> COALESCE(s.total, 0)
ON CONFLICT (idempotency_key) DO NOTHING;

-- 3. Wallet can never go negative
DO $$ BEGIN
  ALTER TABLE tenants ADD CONSTRAINT ck_tenants_balance_nonneg CHECK (credit_balance >= 0);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- 4. Ledger rows belong to a tenant (NOT VALID: enforced for new rows; orphans reported by reconciliation)
DO $$ BEGIN
  ALTER TABLE credit_ledger_and_ai_runs
    ADD CONSTRAINT fk_ledger_tenant FOREIGN KEY (tenant_id) REFERENCES tenants(id) ON DELETE RESTRICT NOT VALID;
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

-- 5. Reconciliation history
CREATE TABLE IF NOT EXISTS ledger_reconciliation_runs (
  id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  started_at    TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at   TIMESTAMPTZ NULL,
  tenants_checked INTEGER NOT NULL DEFAULT 0,
  mismatches    INTEGER NOT NULL DEFAULT 0,
  orphan_rows   INTEGER NOT NULL DEFAULT 0,
  details_jsonb JSONB NOT NULL DEFAULT '[]'::jsonb   -- [{tenant_id, balance, ledger_sum, diff}]
);
```

`gen_random_uuid()` is built into Postgres 13+; the baseline already relies on `pgvector`, so the prod server is ≥13. Take a `pg_dump` before running 0005 in production (the repair inserts rows).

### 5.2 `0006_llm_calls` (owned by PLAN-1, consumed here)

The economics and router consoles need these columns. PLAN-1 owns the DDL; this is the contract:

| Column | Type | Use in admin |
|---|---|---|
| `id` | UUID PK | — |
| `created_at` | TIMESTAMPTZ | Time series |
| `tenant_id`, `tender_id`, `job_id` | UUID NULL | Per-tenant cost, support view |
| `stage_key` | VARCHAR(48) | Router stage (`extract.commercial`, `qa.answer`, …) |
| `profile` | VARCHAR(32) | `TESTING_FREE` / `PRODUCTION_BALANCED` / `PRODUCTION_MAX_QUALITY` |
| `provider`, `model` | VARCHAR(32), VARCHAR(96) | By-model breakdown |
| `prompt_version` | VARCHAR(16) | Prompt A/B |
| `input_tokens`, `cached_input_tokens`, `output_tokens`, `thinking_tokens` | INTEGER | Cost audit |
| `cost_inr` | NUMERIC(12,4) | Economics |
| `latency_ms` | INTEGER | p50/p95 |
| `ok` | BOOLEAN | Error rate |
| `error_code` | VARCHAR(32) NULL | `http_429`, `http_5xx`, `timeout`, `length`, `schema`, `budget` |
| `attempt` | SMALLINT | Retry analysis |
| `fallback_from` | VARCHAR(128) NULL | `provider:model` that failed before this call |
| `dry_run_id` | UUID NULL | Excludes dry-runs from customer economics |

### 5.3 `0007_runtime_config_admin_audit` (PLAN-5, S1)

```sql
CREATE SEQUENCE IF NOT EXISTS runtime_config_version_seq;

CREATE TABLE IF NOT EXISTS runtime_config (
  key         VARCHAR(128) PRIMARY KEY,
  value_jsonb JSONB NOT NULL,
  version     BIGINT NOT NULL,
  updated_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_by  UUID NULL
);

CREATE TABLE IF NOT EXISTS runtime_config_versions (
  id          BIGSERIAL PRIMARY KEY,
  key         VARCHAR(128) NOT NULL,
  version     BIGINT NOT NULL,
  value_jsonb JSONB NULL,              -- NULL = reset to code default
  changed_by  UUID NOT NULL,
  changed_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  reason      TEXT NOT NULL,
  CONSTRAINT uq_rcv_key_version UNIQUE (key, version)
);
CREATE INDEX IF NOT EXISTS ix_rcv_changed_at ON runtime_config_versions (changed_at DESC);

CREATE TABLE IF NOT EXISTS admin_audit_log (
  id            BIGSERIAL PRIMARY KEY,
  occurred_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  actor_user_id UUID NOT NULL,
  actor_email   TEXT NOT NULL,
  actor_role    VARCHAR(16) NOT NULL,
  action        VARCHAR(64) NOT NULL,      -- credits.adjust, config.set, flag.set, tenant.suspend, pii.read, ...
  target_type   VARCHAR(32) NULL,
  target_id     TEXT NULL,
  tenant_id     UUID NULL,
  before_jsonb  JSONB NULL,
  after_jsonb   JSONB NULL,
  reason        TEXT NULL,
  request_id    TEXT NULL,
  ip            INET NULL,
  user_agent    TEXT NULL,
  step_up       BOOLEAN NOT NULL DEFAULT false,
  prev_hash     BYTEA NULL,
  row_hash      BYTEA NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_aal_time   ON admin_audit_log (occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_aal_tenant ON admin_audit_log (tenant_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS ix_aal_action ON admin_audit_log (action, occurred_at DESC);

CREATE OR REPLACE FUNCTION admin_audit_log_block_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'admin_audit_log is append-only'; END $$;

DROP TRIGGER IF EXISTS trg_aal_no_update ON admin_audit_log;
CREATE TRIGGER trg_aal_no_update BEFORE UPDATE OR DELETE ON admin_audit_log
  FOR EACH ROW EXECUTE FUNCTION admin_audit_log_block_mutation();
DROP TRIGGER IF EXISTS trg_aal_no_truncate ON admin_audit_log;
CREATE TRIGGER trg_aal_no_truncate BEFORE TRUNCATE ON admin_audit_log
  FOR EACH STATEMENT EXECUTE FUNCTION admin_audit_log_block_mutation();

-- Admin roles and step-up (used from S6; added now so S1 code can read them)
ALTER TABLE users ADD COLUMN IF NOT EXISTS admin_role VARCHAR(16) NULL;
DO $$ BEGIN
  ALTER TABLE users ADD CONSTRAINT ck_users_admin_role
    CHECK (admin_role IS NULL OR admin_role IN ('support','ops','finance','superadmin'));
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
UPDATE users SET admin_role = 'superadmin' WHERE role IN ('admin','superadmin') AND admin_role IS NULL;
ALTER TABLE users ADD COLUMN IF NOT EXISTS admin_totp_secret_enc TEXT NULL;

-- Dry-runs and A/B evaluations launched from the AI console
CREATE TABLE IF NOT EXISTS ai_dry_runs (
  id           UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  kind         VARCHAR(16) NOT NULL CHECK (kind IN ('dry_run','ab_eval')),
  tender_id    UUID NULL,
  eval_case_ids TEXT[] NULL,
  stages       TEXT[] NOT NULL,
  variant_a    JSONB NOT NULL,              -- {"profile": "...", "overrides": {stage_key: route}, "prompts": {stage_key: "v3"}}
  variant_b    JSONB NULL,
  status       VARCHAR(16) NOT NULL DEFAULT 'queued',   -- queued|running|done|failed
  result_jsonb JSONB NULL,
  cost_inr     NUMERIC(12,4) NOT NULL DEFAULT 0,
  created_by   UUID NOT NULL,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  finished_at  TIMESTAMPTZ NULL
);

-- Outbound integration calls (ITR, Brevo, Razorpay) for health and spend
CREATE TABLE IF NOT EXISTS integration_events (
  id          BIGSERIAL PRIMARY KEY,
  created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
  provider    VARCHAR(16) NOT NULL,          -- itr|brevo|razorpay
  operation   VARCHAR(48) NOT NULL,          -- search|tender|documents|send_email|create_order|fetch_payment|webhook
  status_code INTEGER NULL,
  ok          BOOLEAN NOT NULL,
  latency_ms  INTEGER NULL,
  cost_inr    NUMERIC(10,4) NOT NULL DEFAULT 0,
  tenant_id   UUID NULL,
  error       TEXT NULL
);
CREATE INDEX IF NOT EXISTS ix_ie_provider_time ON integration_events (provider, created_at DESC);
```

**Immutability caveat.** The app connects as the table owner, and an owner can drop a trigger. The trigger stops accidental and application-level mutation. Tamper evidence comes from the hash chain: `row_hash = sha256(prev_hash || canonical_json(actor_user_id, action, target_type, target_id, tenant_id, before_jsonb, after_jsonb, reason, occurred_at))`, computed in the writer under `pg_advisory_xact_lock(hashtext('admin_audit_log'))`. A nightly job exports the day's rows as JSONL to object storage (R2). `GET /api/admin/audit/verify-chain` recomputes the chain. If the host later supports a second DB role, grant the app role `INSERT, SELECT` only.

### 5.4 `0014_email_lifecycle` (owned by PLAN-4, consumed here)

The email console reads `email_events`, `email_suppressions` (soft-lifted via `lifted_at`, never deleted), `lifecycle_sends` (statuses include `sent`, `skipped_flag`, `skipped_holdout`, `cancelled`), `consent_events` and `email_preferences` from PLAN-4. Broadcasts are created as Brevo campaigns (`POST /v3/emailCampaigns`) by PLAN-4; no local campaign table is needed. PLAN-4 also owns the `/api/admin/email/*` API (section 7.4); PLAN-5 adds role checks, step-up and the screen.

### 5.5 `0015_pricing_v2` (PLAN-5, S7)

```sql
ALTER TABLE subscription_plans ADD COLUMN IF NOT EXISTS price_paise BIGINT NULL;
ALTER TABLE subscription_plans ADD COLUMN IF NOT EXISTS bonus_credits INTEGER NOT NULL DEFAULT 0;
ALTER TABLE subscription_plans ADD COLUMN IF NOT EXISTS pack_version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE subscription_plans ADD COLUMN IF NOT EXISTS is_legacy BOOLEAN NOT NULL DEFAULT false;
UPDATE subscription_plans SET price_paise = ROUND(price_inr * 100)::bigint WHERE price_paise IS NULL;

ALTER TABLE payment_orders ADD COLUMN IF NOT EXISTS pack_version INTEGER NULL;
ALTER TABLE payment_orders ADD COLUMN IF NOT EXISTS buyer_state_code CHAR(2) NULL;

CREATE TABLE IF NOT EXISTS invoice_series (
  fy        VARCHAR(5) PRIMARY KEY,           -- '26-27'
  last_seq  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS invoices (
  id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  invoice_no       VARCHAR(16) NOT NULL UNIQUE,   -- 'BB/26-27/000123' (15 chars; GST limit is 16)
  fy               VARCHAR(5) NOT NULL,
  seq              INTEGER NOT NULL,
  payment_order_id UUID NOT NULL UNIQUE REFERENCES payment_orders(id),
  tenant_id        UUID NOT NULL REFERENCES tenants(id),
  seller_jsonb     JSONB NOT NULL,                -- legal name, GSTIN, state code, address (snapshot)
  buyer_jsonb      JSONB NOT NULL,                -- name, GSTIN (nullable), state code, address
  place_of_supply  CHAR(2) NOT NULL,
  tax_type         VARCHAR(10) NOT NULL CHECK (tax_type IN ('CGST_SGST','IGST')),
  sac              VARCHAR(8) NOT NULL,
  taxable_paise    BIGINT NOT NULL,
  cgst_paise       BIGINT NOT NULL DEFAULT 0,
  sgst_paise       BIGINT NOT NULL DEFAULT 0,
  igst_paise       BIGINT NOT NULL DEFAULT 0,
  total_paise      BIGINT NOT NULL,
  issued_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_invoices_fy_seq UNIQUE (fy, seq)
);
```

Invoice numbers are allocated inside the "mark paid" transaction with `UPDATE invoice_series SET last_seq = last_seq + 1 WHERE fy = :fy RETURNING last_seq` (row lock; a rollback also rolls back the increment, so the series stays gapless). The SAC code used today is `998313` (`plans.py:899`); **confirm the correct SAC, seller GSTIN, state code and place-of-supply rules with a CA before go-live.**

---

## 6. Runtime configuration service

### 6.1 Contract

File: `backend/app/services/runtime_config.py`.

```python
@dataclass(frozen=True)
class ConfigKey:
    pattern: str            # exact key or prefix pattern like "ai.stage.*"
    adapter: TypeAdapter    # pydantic validation of the JSON value
    default: Any            # code default (used when no DB row)
    write_role: str         # minimum admin role: 'ops' | 'finance' | 'superadmin'
    reader: str             # dotted path of the code that reads it (documentation + test target)
    description: str

CONFIG_SCHEMA: list[ConfigKey]

async def get(key: str) -> Any
async def get_prefix(prefix: str) -> dict[str, Any]
async def set_value(db, key: str, value: Any, actor: AdminActor, reason: str) -> ConfigChange
async def reset_value(db, key: str, actor: AdminActor, reason: str) -> ConfigChange
def invalidate() -> None
```

### 6.2 Keys (from the shared contracts)

| Key | Type / default | Write role | Reader |
|---|---|---|---|
| `pricing.stage_costs` | `{read:15, eligibility:25, bid_file:60, question:1}` | finance | `credits.stage_cost()` replaces `STAGE_CREDIT_COSTS` lookups (`credits.py:31-49`) |
| `pricing.free_daily_reads` | int 1 (0–5) | finance | `credits.charge()` daily pass (`credits.py:149-151`) |
| `pricing.company_doc_reads_per_day` | int 30 (0–200) | finance | `credits.record_company_doc_read()` (`credits.py:416-450`) |
| `pricing.signup_bonus_credits` | int 25 (0–200) | finance | signup paths in `be/api/auth.py`; granted only after email verification |
| `pricing.question_free_per_tender` | int 20 (0–100) | finance | `be/api/rag.py` charge site: first 20 questions per paid tender free, then `question` cost |
| `pricing.credit_validity_days` | int 365 | finance | nightly `credit_expiry` job (Phase E) |
| `ai.profile` | enum `TESTING_FREE` / `PRODUCTION_BALANCED` / `PRODUCTION_MAX_QUALITY` | superadmin | `llm_router.resolve_route()` |
| `ai.stage.<stage_key>` | `StageRoute` override | superadmin | `llm_router.resolve_route()` |
| `ai.prompt.<stage_key>` | version id string, e.g. `"v3"` | superadmin | prompt loader (PLAN-1) |
| `ai.budget.daily_inr_global` | number (₹) | superadmin | router budget guard |
| `ai.budget.per_tenant_daily_inr` | number (₹) | superadmin | router budget guard (free operations only) |
| `email.automation.<flow_key>` | bool | ops | PLAN-4 flow scheduler |
| `email.sandbox` | bool false | superadmin | PLAN-4 `email_service.send()` adds `X-Sib-Sandbox: drop` |
| `flags.<name>` | bool | ops (superadmin for `maintenance_mode`, `ai_paused`) | named reader per flag (6.5) |
| `billing.seller` | `{legal_name, gstin, state_code, address}` | superadmin | invoice issuer (Phase E) |

`StageRoute` (shape shared with PLAN-1):

```json
{
  "provider": "gemini",
  "model": "gemini-4-hydrogen",
  "temperature": 0.0,
  "max_output_tokens": 8192,
  "thinking_budget": 0,
  "timeout_s": 90,
  "fallback": [{"provider": "gemini", "model": "gemini-3.5-flash-lite"},
               {"provider": "groq", "model": "openai/gpt-oss-120b"}]
}
```

Profile defaults live in code (`backend/app/services/ai_profiles.py`, `PROFILE_DEFAULTS: dict[str, dict[str, StageRoute]]`, owned by PLAN-1). The model ids per stage and profile are specified in `02-AI-PIPELINE-AND-MODEL-ARCHITECTURE.md`. The admin console validates every model id against `ALLOWED_MODELS` in the same file, so a typo is a 422, not an outage.

Seeded `PRODUCTION_BALANCED` defaults (from the 02 matrix): `triage.classify` gemini-3.1-flash-lite → groq `openai/gpt-oss-20b`; `ocr.page` gemini-3.5-flash-lite → gemini-3.1-flash-lite; `extract.commercial` / `extract.submission` / `extract.scope_boq` gemini-3.5-flash-lite → gemini-4-hydrogen; `extract.qualification` gemini-4-hydrogen → gemini-3.5-flash-lite → groq `openai/gpt-oss-120b` (text ≤100k); `verify.critic` / `compliance.reasoning` gemini-4-hydrogen → groq `openai/gpt-oss-120b`; `corrigendum.diff` / `boq.review` / `company.doc_extract` / `summary.hindi` gemini-3.5-flash-lite → gemini-4-hydrogen; `qa.answer` groq `openai/gpt-oss-120b` → gemini-3.1-flash-lite; `qa.rewrite` groq `openai/gpt-oss-20b` → gemini-3.1-flash-lite; `bidpack.narrative` / `bidpack.prebid` gemini-4-hydrogen → gemini-3.8-flash; `bidpack.review` gemini-4-hydrogen → groq `openai/gpt-oss-120b`. `ALLOWED_MODELS` must **exclude** `llama-3.3-70b-versatile` and `llama-3.1-8b-instant` (left Groq self-serve on 16 Aug 2026; prod still defaults to the 70B model today, `be/core/config.py:93,100`) and every Gemini 2.5 model. `TESTING_FREE` must never route customer company documents (`company.doc_extract`) to a free tier, because free-tier content is used for training; in that profile the stage uses a paid key or is disabled.

### 6.3 Cache and invalidation

- Each process holds `{values, loaded_version, checked_at}`.
- On any `get()`, if `now − checked_at > 30 s`, run `SELECT COALESCE(MAX(version), 0) FROM runtime_config_versions`. If it differs from `loaded_version`, reload all rows. One cheap indexed query per process per 30 s.
- A write in this process calls `invalidate()` after commit, so the writer sees its change immediately. Other processes see it within 30 s. Today prod runs one worker (`backend/Dockerfile:35`), so propagation is immediate in practice.
- Each write takes `nextval('runtime_config_version_seq')`, upserts `runtime_config`, inserts `runtime_config_versions`, and writes `admin_audit_log`, all in one transaction.
- Optional later: `NOTIFY runtime_config` and `LISTEN` in each process for sub-second propagation.

### 6.4 Failure modes

| Failure | Behaviour |
|---|---|
| DB unreachable on refresh | Keep last values; log `runtime_config_refresh_failed`; retry next `get()` after 30 s |
| No cache and DB unreachable (cold start) | Return code defaults; never raise to the request |
| Invalid stored JSON (manual SQL edit) | Validate on load; fall back to the default for that key; log `runtime_config_invalid` and raise a Sentry event |
| Unknown key written | 422 `unknown_config_key` |
| Value out of range | 422 with the pydantic error |
| Concurrent writes to one key | Both succeed in order; history keeps both versions; last write wins |
| Price change mid-flow | Applies to charges after commit. A user who saw "25 credits" and pays after a change to 30 pays 30; the 402 `required` field and the button cost come from the server (`src/data/hooks.js:198`), so the UI shows the new price on the next fetch. Already-paid stages stay paid and re-runs stay free. |

### 6.5 Flags and their readers

| Flag | Reader | Effect when on |
|---|---|---|
| `flags.maintenance_mode` | new middleware in `be/main.py` | 503 `{"code":"maintenance","message":...}` for non-admin API calls except `/api/health`, `/api/auth/me`, `/api/config/public`, `/api/config/flags`, `/api/plans/razorpay/webhook` and `/api/plans/razorpay/verify-payment` (payments must still settle) |
| `flags.ai_paused` | `llm_router` + paid-stage endpoints | New paid stages return 503 `ai_paused` before charging; running jobs finish |
| `flags.guest_trials` | `be/api/trial.py` | Off: `/try` returns 503 `trials_paused` |
| `flags.experimental_ai` | `be/api/advanced_ai.py:33-49` (replaces env `enable_experimental_ai`) | Off: 410 as today |
| `flags.corrigendum_watch` | PLAN-2 watcher job | Off: no ITR polling |
| `flags.boq_analyzer` | PLAN-2 BOQ analysis | Off: BOQ tab shows parsed items only |
| `flags.prebid_generator` | PLAN-2 pre-bid generator | Off: section hidden |
| `flags.workbench_ui` | frontend via `GET /api/config/flags` | Off: classic tender tabs |

`GET /api/config/flags` (no auth, owned by PLAN-5 Phase B) returns `{"flags": {"workbench_ui": true, "guest_trials": true, ...}}` (every `flags.*` key except `maintenance_mode` internals). `GET /api/config/public` (no auth) returns `{"costs": {...}, "flags": {"workbench_ui": true, ...}, "free_daily_reads": 1}` with only the public subset. The frontend replaces the hard-coded fallback in `src/data/tender.js:14` and the Pricing table in `src/screens/public/Pricing.jsx:10-15` with it.

---

## 7. The Deep Admin Control Center

Route map (Phase D, all lazy, all inside the product's design system):

```
/admin                      Overview
/admin/tenants              Tenant search
/admin/tenants/:id          Tenant support view
/admin/economics            Unit economics & credit control
/admin/ai                   AI pipeline & model router
/admin/ai/prompts           Prompt versions & diff
/admin/ai/dry-runs[/:id]    Dry-runs & A/B evaluations
/admin/email                Email flows, templates, events, suppressions, broadcasts
/admin/jobs                 Job queue
/admin/health               System health, integrations, providers
/admin/flags                Feature flags & kill switches
/admin/audit                Admin audit trail (+ chain verification)
/admin/team                 Admin roles (superadmin)
```

Overview layout:

```
┌──────────────────────────────────────────────────────────────────────────────────────┐
│ Admin · Overview                                  Profile: PRODUCTION_BALANCED  [AI ▸] │
├───────────────┬───────────────┬───────────────┬───────────────┬──────────────────────┤
│ Revenue 30 d  │ AI cost 30 d  │ Gross margin  │ Liability     │ Health               │
│ ₹42,310 ex-GST│ ₹6,904        │ 83.7%         │ 18,450 cr     │ ● Jobs ok  ● Email ok │
│ ▁▂▃▅▆▇ daily  │ ▁▁▂▂▃▃ daily  │ by stage ▸    │ ≈ ₹14,200     │ ● Groq 429 2.1%      │
├───────────────┴───────────────┴───────────────┴───────────────┴──────────────────────┤
│ Needs attention                                                                        │
│  ▲ 3 failed jobs (ingest_document) in 24 h               [Open jobs]                  │
│  ▲ Ledger reconciliation: 0 mismatches (02:30 IST)        [History]                   │
│  ▲ 2 payment orders created > 30 min, unpaid               [Reconcile]                 │
│  ▲ Brevo hard bounces 1.8% (7 d)                            [Suppressions]             │
├──────────────────────────────────────────────────────────────────────────────────────┤
│ Funnel (30 d): signups 212 → free read 141 → paid read 38 → eligibility 29 → bid file 11│
│ Recent admin actions (last 5) ................................................ [Audit] │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

(Numbers above illustrate layout only.)

### 7.1 AI Pipeline & Model Router Console (`/admin/ai`)

**Purpose:** switch the global profile during a free-tier test, a 429 storm or a model retirement; tune one stage without touching the others; prove a change is better before it reaches customers.

Layout:

```
┌ AI pipeline ─────────────────────────────────────────────────────────────────────────┐
│ Global profile  (●) PRODUCTION_BALANCED  ( ) PRODUCTION_MAX_QUALITY  ( ) TESTING_FREE │
│                 [Change profile…]  needs superadmin + step-up + reason                │
│ Budget today: ₹412 / ₹2,000 global · per-tenant free-ops cap ₹25    [Edit budgets]    │
├──────────────────────────────────────────────────────────────────────────────────────┤
│ Stage               Route (source)                 Temp MaxOut Think T/O  Fallback  24 h: calls p50  err 429  ₹/call │
│ triage.classify     groq/<model> (profile)          0.0  1k    0     20s  gemini/…        1,204  0.6s 0.2% 1.1% 0.02 │
│ extract.commercial  gemini/<model> (OVERRIDE ●)     0.0  8k    0     90s  groq/…            301  14s  1.0% 0.0% 0.71 │
│ ...                                                                                      [Edit] [Reset] [Probe]      │
├──────────────────────────────────────────────────────────────────────────────────────┤
│ Providers   groq ● closed (2/3 429 in 60 s)   gemini ● closed   openrouter ○ no key    │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

Edit drawer (`Sheet`): provider select, model select (from `ALLOWED_MODELS[provider]`), temperature (0–1, step 0.1), max output tokens (256–65 536), thinking budget (0–32 768; hidden for providers without it), timeout (5–300 s), ordered fallback list (max 3), reason. **Probe** sends a 1-line fixed prompt through the exact route and shows latency, token counts and the first 200 chars of output. It is billed to `llm_calls` with `stage_key='admin.probe'` and no tenant.

**Fallback semantics (router contract, PLAN-1 implements):**

- Try the primary, then each fallback in order, on `http_429`, `http_5xx`, `timeout`, or a provider network error.
- Do **not** fall back on `schema` or `length` errors from the same input class; those go to the stage's own repair/split logic in PLAN-1.
- Circuit breaker per `provider:model` per process: 3 failures (429/5xx/timeout) within 60 s opens it for 120 s; the route skips to the next entry; a half-open single call closes it on success. State is shown in the Providers strip and in `GET /api/admin/ai/providers/health`.
- Every attempt writes one `llm_calls` row (`attempt`, `fallback_from`, `error_code`).

**Budget guard:**

- `ai.budget.daily_inr_global`: when today's (IST) `SUM(llm_calls.cost_inr)` crosses it, the router sets an in-memory `ai_budget_exceeded` state (checked every 60 s from the DB). New paid stages return 503 `ai_budget_paused` **before charging**. Running jobs finish. The overview shows a red banner and Sentry fires once.
- `ai.budget.per_tenant_daily_inr`: applies to **free** operations only (company document reads, guest trials, free re-runs of bid file and final check). Over the cap, those return 429 `ai_daily_limit` with a reset time. A first paid run is never blocked by the per-tenant cap.

**Prompt registry (`/admin/ai/prompts`):**

- Prompt files live in the repo at `backend/app/prompts/<stage_key>/v<N>.md` with front matter `{version, created, author, notes, output_schema}` (PLAN-1 owns the files and the loader).
- The console lists stages, the active version (`ai.prompt.<stage_key>`, default = highest shipped version), all shipped versions, and a unified diff between any two (server-side `difflib.unified_diff`).
- Switching the active version is a superadmin config write with reason and step-up. Editing prompt text is not possible from the console.

**Dry-run and A/B (`/admin/ai/dry-runs`):**

- Input: either one `tender_id` (superadmin only; writes a `pii.read` audit row) or a set of eval case ids from the PLAN-1 golden set; the stages to run; variant A and optional variant B, each `{profile, overrides, prompts}`.
- Runs as job kind `ai_dry_run` (registered in `be/services/jobs.py`). The job loads the tender's parsed IR (`parsed_artifacts`) and calls the PLAN-1 pipeline with `persist=False` and `dry_run_id`. Nothing is written to tender tables, the ledger or customer notifications.
- Output: per variant: fields extracted, requirement count by category, citation `verified` rate, value-verified rate, eligibility verdict (when the tender's company profile is used), cost (₹), latency per stage; plus a side-by-side field diff. A/B over eval cases uses the PLAN-1 harness scorer (`run_eval(variant, case_ids) -> EvalReport`) and shows field recall, precision, citation-verified rate, cost per case, p50 latency, with deltas.
- Guardrail: a dry-run estimates cost first (pages × stage token estimate × route price) and requires confirmation above ₹50.

**Endpoints:**

| Method | Path | Role | Request | Response |
|---|---|---|---|---|
| GET | `/api/admin/ai/routes` | ops | — | `{"profile":"PRODUCTION_BALANCED","config_version":1234,"stages":[{"stage_key":"extract.commercial","route":{StageRoute},"source":"override","stats_24h":{"calls":301,"p50_ms":14000,"p95_ms":31000,"error_rate":0.01,"rate_429":0.0,"cost_inr":213.7}}]}` |
| PUT | `/api/admin/ai/profile` | superadmin + step-up | `{"profile":"TESTING_FREE","reason":"..."}` | `{"profile":"TESTING_FREE","config_version":1235}` |
| PUT | `/api/admin/ai/stages/{stage_key}` | superadmin + step-up | `{"route":{StageRoute},"reason":"..."}` | `{"stage_key":"...","route":{...},"config_version":1236}`; 422 `unknown_model` / `unknown_stage` |
| DELETE | `/api/admin/ai/stages/{stage_key}` | superadmin + step-up | `{"reason":"..."}` | `{"stage_key":"...","source":"profile"}` |
| POST | `/api/admin/ai/stages/{stage_key}/probe` | superadmin | `{"route":{StageRoute}}` (optional; default = effective) | `{"ok":true,"latency_ms":812,"input_tokens":31,"output_tokens":12,"sample":"..."}` |
| GET | `/api/admin/ai/providers/health` | ops | — | `{"providers":[{"provider":"groq","calls_1h":410,"err_1h":3,"rate_429_1h":0.012,"breakers":[{"model":"...","state":"closed","opened_at":null}]}]}` |
| GET | `/api/admin/ai/prompts` | ops | — | `[{"stage_key":"extract.commercial","active":"v3","versions":["v1","v2","v3"]}]` |
| GET | `/api/admin/ai/prompts/{stage_key}/diff?from=v2&to=v3` | ops | — | `{"diff":"--- v2\n+++ v3\n..."}` |
| PUT | `/api/admin/ai/prompts/{stage_key}/active` | superadmin + step-up | `{"version":"v3","reason":"..."}` | `{"stage_key":"...","active":"v3"}` |
| POST | `/api/admin/ai/dry-runs` | superadmin | `{"kind":"dry_run","tender_id":"...","stages":["extract.commercial"],"variant_a":{...},"variant_b":{...},"confirm_cost_inr":38.5}` | 202 `{"dry_run_id":"...","estimated_cost_inr":38.5}` |
| GET | `/api/admin/ai/dry-runs/{id}` | superadmin | — | `{"status":"done","a":{metrics,outputs},"b":{...},"diff":[{"field":"emd_inr","a":250000,"b":250000}]}` |
| PUT | `/api/admin/config/ai.budget.daily_inr_global` | superadmin + step-up | `{"value":2000,"reason":"..."}` | generic config response (7.2) |

**Failure modes:** an override pointing at a retired model → probe fails, save still allowed only with `force=true` and a second reason, and the breaker plus fallback chain carry live traffic; a profile switch while jobs run → running jobs keep the route resolved at call time, so a single job may mix routes (recorded per call in `llm_calls.profile`); provider key missing → the route editor shows the provider as "no key" and refuses to save it as primary.

### 7.2 Unit Economics & Credit Control (`/admin/economics`)

**Definitions (shown on the page):**

- *Revenue (ex-GST)* = `SUM(payment_orders.amount_paise)/100 / 1.18` for `status='paid' AND mode='razorpay'`.
- *Blended ₹ per credit* per tenant = revenue ex-GST ÷ credits purchased. Signup bonus, admin grants and refunds carry ₹0.
- *Credit revenue of a stage* = net credits burned in that stage × the tenant's blended ₹ per credit. Free daily reads have ₹0 revenue and real cost; they show as "acquisition cost".
- *AI cost* = `SUM(llm_calls.cost_inr)` excluding `dry_run_id IS NOT NULL` and `stage_key='admin.probe'`.
- *Stage mapping* for `llm_calls.stage_key`: `triage.*`, `ocr.page`, `extract.*`, `verify.critic`, `corrigendum.diff`, `boq.review`, `summary.hindi` → **read**; `compliance.reasoning`, `bidpack.prebid` → **eligibility**; `bidpack.narrative`, `bidpack.review` → **bid file**; `qa.*` → **question**; `company.doc_extract` → **free setup**; `trial.teaser` → **guest trial**.
- *Ledger mapping*: `stage1_screening` and `daily_free_screening` → read; `stage2_eligibility` → eligibility; `stage3_compile` → bid file; `rag_query` → question; refunds net against their stage.

Layout:

```
┌ Unit economics ──────────────── Range [Last 30 days ▾]  Group [Stage ▾]  [Export CSV] ┐
│ Revenue ex-GST ₹42,310 · Credits sold 61,500 · Burned 38,210 · Refunded 1,140         │
│ AI cost ₹6,904 · Gross margin 83.7% · Liability 18,450 cr ≈ ₹14,200                   │
├──────────────────────────────────────────────────────────────────────────────────────┤
│ Stage        Runs  Paid  Free  Refunds  Credits  Revenue  AI cost  ₹/run  Margin       │
│ Read          612   281   331      9     4,215   ₹3,120   ₹2,950   4.82   5.4% ▲ low   │
│ Eligibility   244   244     0      2     6,100   ₹4,510     ₹380   1.56   91.6%        │
│ Bid file       97    97     0      1     5,820   ₹4,300   ₹1,640  16.90   61.9%        │
│ Question    1,904 1,904     0      7     1,904   ₹1,410     ₹210   0.11   85.1%        │
│ Free setup    880     —   880      —         —       —     ₹410   0.47   (acq. cost)   │
├──────────────────────────────────────────────────────────────────────────────────────┤
│ By model: provider/model · calls · tokens in/out · ₹ · p50 · error%                   │
│ Top 20 tenants by AI cost: name · revenue · AI cost · margin · free-ops cost  [Open ▸]│
├──────────────────────────────────────────────────────────────────────────────────────┤
│ Pricing (finance)  read 15 · eligibility 25 · bid file 60 · question 1  [Edit…]        │
│ Free caps          daily reads 1 · company docs 30/day · signup bonus 25  [Edit…]      │
│ Ledger             last reconciliation 02:30 IST · 0 mismatches          [History]     │
└──────────────────────────────────────────────────────────────────────────────────────┘
```

(Numbers illustrate layout only.)

**Endpoints:**

| Method | Path | Role | Request | Response |
|---|---|---|---|---|
| GET | `/api/admin/economics/summary?from=2026-11-15&to=2026-12-15&group=stage` | finance, superadmin | — | `{"revenue_inr_ex_gst":42310.0,"gst_inr":7615.8,"credits_sold":61500,"credits_free_granted":5300,"credits_burned":38210,"credits_refunded":1140,"liability_credits":18450,"liability_inr":14200.0,"ai_cost_inr":6904.2,"gross_margin_pct":83.7,"by_stage":[{"stage":"read","runs":612,"paid_runs":281,"free_runs":331,"refunds":9,"credits":4215,"revenue_inr":3120.0,"ai_cost_inr":2950.0,"cost_per_run_inr":4.82,"margin_pct":5.4}],"by_model":[{"provider":"gemini","model":"...","calls":1840,"input_tokens":3.1e7,"output_tokens":2.2e6,"cost_inr":4410.0,"p50_ms":9100,"error_rate":0.008}],"daily":[{"date":"2026-12-14","revenue_inr":1510.0,"ai_cost_inr":240.0,"credits_burned":1320}]}` |
| GET | `/api/admin/economics/tenants?from&to&sort=margin_asc&limit=20` | finance | — | `[{"tenant_id":"...","name":"...","revenue_inr":0.0,"ai_cost_inr":38.2,"margin_pct":null,"free_ops_cost_inr":31.0}]` |
| GET | `/api/admin/config?prefix=pricing.` | finance | — | `{"items":[{"key":"pricing.stage_costs","value":{...},"default":{...},"is_default":false,"version":1201,"updated_at":"...","updated_by":"..."}]}` |
| PUT | `/api/admin/config/{key}` | per key `write_role` + step-up | `{"value":...,"reason":"..."}` | `{"key":"...","value":...,"version":1240}`; 403 `role_required` / 401 `step_up_required` / 422 |
| DELETE | `/api/admin/config/{key}` | per key + step-up | `{"reason":"..."}` | `{"key":"...","value":<default>,"is_default":true}` |
| GET | `/api/admin/config/{key}/history` | per key read | — | `[{"version":1240,"value":...,"changed_by":"...","changed_at":"...","reason":"..."}]` |
| POST | `/api/admin/tenants/{id}/credits` | finance + step-up | `{"delta":-30,"reason":"Reverse disputed top-up RZP pay_...","idempotency_key":"c2b1-..."}` | 200 `{"tenant_id":"...","old_balance":30,"new_balance":0,"ledger_id":"...","replayed":false}`; 409 `{"code":"insufficient_balance","available":30,"requested":-100}` |
| POST | `/api/admin/tenants/{id}/refunds` | ops + step-up | `{"ledger_id":"...","reason":"..."}` | `{"refunded":true,"credits":25,"new_balance":55}` via `credits.refund()` (`credits.py:194-242`) |
| GET | `/api/admin/ledger/reconciliation` | finance | — | `{"last_run":{"started_at":"...","tenants_checked":512,"mismatches":0,"orphan_rows":0,"details":[]}}` |
| POST | `/api/admin/ledger/reconciliation/run` | ops | — | 202 `{"job_id":"..."}` |
| POST | `/api/admin/tenants/{id}/ledger-repair` | finance + step-up | `{"reason":"...","expected_diff":-70}` | `{"ledger_id":"...","credits_delta":-70}` (refuses if the live diff ≠ `expected_diff`) |
| GET | `/api/admin/payments?status=created&older_than_min=30` | finance | — | `[{"order_id":"order_...","tenant_id":"...","amount_inr":499,"created_at":"...","status":"created"}]` |
| POST | `/api/admin/payments/{order_id}/reconcile` | finance | — | `{"status":"paid","credited":500}` or `{"status":"created","razorpay_status":"attempted"}` |

**7.2.4 Nightly ledger reconciliation:** job kind `ledger_reconcile`, enqueued by `scheduler.tick()` after 02:30 IST with `dedupe_key = "ledger-reconcile:YYYY-MM-DD"`. It runs:

```sql
SELECT t.id, t.credit_balance, COALESCE(SUM(l.credits_delta), 0) AS ledger_sum
FROM tenants t LEFT JOIN credit_ledger_and_ai_runs l ON l.tenant_id = t.id
GROUP BY t.id HAVING t.credit_balance <> COALESCE(SUM(l.credits_delta), 0);
```

plus an orphan count (`ledger rows whose tenant_id is not in tenants`). It writes `ledger_reconciliation_runs`. Mismatches raise a Sentry event and an admin notification. **No automatic fix**: the repair button posts a `ledger_repair` row with a reason and the observed diff.

**Payment reconciliation:** job kind `payment_reconcile` every 15 minutes (scheduler, dedupe per quarter-hour) for orders in `created` older than 30 minutes and younger than 7 days. It fetches the order's payments from Razorpay; a captured payment is credited through the same locked, idempotent path as the webhook (ledger key `rzp-{payment_id}`, `plans.py:933-1056`). This closes the "paid, closed the tab, webhook secret unset" hole (`docs/ROADMAP_STATUS.md:24`).

**Failure modes:** price edit with a wrong type → 422; finance tries `ai.*` → 403; reconciliation query timeout on a large ledger → job retries with backoff, and the page shows the last successful run with its age; Razorpay API down during reconcile → the order stays `created` and the next run retries; double-click on "Adjust" → same `idempotency_key`, second call returns `replayed: true`.

### 7.3 User, Tenant & Support Ops (`/admin/tenants`, `/admin/tenants/:id`)

**Tenant search:** one indexed query with joins (fixes the N+1 at `admin.py:204-282`); filters `q` (name, user email, GSTIN from `company_facts.fact_key='gstin'`), `status` (active/suspended), `paid` (≥1 paid order), `anonymous` (excluded by default), `sort` (created, last_active, revenue, ai_cost).

**Tenant support view:**

```
┌ Shree Infra Projects ● active · created 2026-11-02 · last active 2 h ago ─────── [Actions ▾] ┐
│ Users: o***@s***.in (owner, verified, Google) · last login 2026-12-15 09:12 IST                 │
│ Wallet 55 cr · Paid ₹998 (2 orders) · Refunds 1 · Profile readiness 72% (missing: CA cert FY25)  │
├ Tenders ────────────────────────────────────────────────────────────────────────────────────────┤
│ Title                          Status  Stage      Closes      Paid stages         Last job        │
│ CPWD Dispensary, Rohini        ready   preparing  19 Dec      read, eligibility   done 3 m        │
│ PWD Road Widening Sec-4        error   new        —           (read refunded)     failed: scanned │
├ Jobs (24 h) ─ failed 1 · running 0 · queued 0 ──────────────────────────── [Retry] [Fail+refund] ┤
├ Ledger (paged, true balance_after) ─────────────────────────────────────────────────────────────┤
├ Payments ── order_… ₹499 paid 12 Dec · invoice BB/26-27/000041 ────────────────────────────────┤
├ Emails (last 20) ── digest delivered · OTP delivered (code hidden) · welcome soft_bounce ────────┤
├ Notes (internal) ──────────────────────────────────────────────────────────── [Add note] ───────┤
└────────────────────────────────────────────────────────────────────────────────────────────────┘
Actions: Adjust credits (finance) · Refund a charge (ops) · Suspend / Reactivate (ops) ·
         Force sign-out (ops) · Show unmasked PII (ops+, audited) · Open tender read-only
```

**Masking for `support`:** emails `o***@s***.in`; phone last 4 digits; GSTIN `07AAB•••••••1Z5`; PAN `AAB•••••F`; turnover and net worth as bands (`₹1–5 Cr`); company document filenames shown, contents never. `ops`, `finance` and `superadmin` can press "Show unmasked" which writes `pii.read` with the target and reason.

**Endpoints:**

| Method | Path | Role | Request | Response |
|---|---|---|---|---|
| GET | `/api/admin/tenants?q=&status=&paid=&anonymous=false&sort=&page=&page_size=` | support | — | `{"items":[{"id":"...","name":"...","owner_email":"o***@s***.in","is_active":true,"balance":55,"paid_inr":998,"tenders":4,"last_active_at":"..."}],"total":512}` |
| GET | `/api/admin/tenants/{id}?unmasked=false` | support (`unmasked=true`: ops+, audited) | — | `{"tenant":{...},"users":[...],"readiness":{"pct":72,"missing":["ca_certificate_fy2025"]},"wallet":{"balance":55},"tenders":[{"id":"...","title":"...","status":"ready","bid_stage":"preparing","closing_at":"...","paid_stages":["read","eligibility"],"last_job":{"status":"done","at":"..."}}],"jobs":{"failed":[...],"running":[...]},"refunds":[...],"payments":[...],"emails":[...],"notes":[...]}` |
| GET | `/api/admin/tenants/{id}/ledger?cursor=` | support | — | Ledger page with `balance_after` computed from the ledger sum, not the wallet |
| GET | `/api/admin/tenders/{id}` | support | — | Read-only: status, documents (filename, category, processing_status/error), requirement counts by `citation_status`, `llm_calls` summary (count, ₹, errors), ledger rows. No document text. |
| PATCH | `/api/admin/tenants/{id}/status` | ops | `{"is_active":false,"reason":"Chargeback on pay_..."}` (reason ≥10 required) | `{"is_active":false}` |
| POST | `/api/admin/users/{id}/force-signout` | ops | `{"reason":"..."}` | `{"token_version":4}`; increments `users.token_version`, which `_check_session` already enforces (`be/core/security.py:96-113`) |
| POST | `/api/admin/tenants/{id}/notes` | support | `{"text":"..."}` | `{"notes":[...]}` (appends to `tenants.account_notes` with author and time) |
| POST | `/api/admin/jobs/{id}/retry` | ops | `{"reason":"..."}` | `{"status":"queued"}` |
| POST | `/api/admin/jobs/{id}/fail` | ops | `{"reason":"..."}` | `{"status":"failed","refunded":true}`; runs the kind's `on_failure` hook (ingest → refund read) |

No `POST /api/admin/impersonate` exists, by design.

**Failure modes:** force sign-out on the admin's own account → allowed with a warning, takes effect on the next request; suspending a tenant with a running job → the job finishes (charges already happened), the user sees the suspended dialog on the next request (`src/app/AppShell.jsx:310-335`); masking bug leaking PII → covered by a test asserting no raw email in the `support` response.

### 7.4 Brevo Email & Campaign Control (`/admin/email`)

Depends on PLAN-4 (`0014_email_lifecycle`, rebuilt `email_service`). Sub-tabs: **Flows**, **Templates**, **Metrics**, **Suppressions**, **Logs**, **Campaigns**.

```
┌ Email ── Flows | Templates | Metrics | Suppressions | Logs | Campaigns ── Sandbox ○ off ┐
│ Flow                   On   Sent 7d  Deliv%  Open%  Click%  Bounce%  Spam   Last sent    │
│ welcome_d0             ●    188      99.1    61.2   22.0    0.5      0      09:14 IST    │
│ digest_daily           ●    1,320    98.7    44.8   18.3    0.9      1      07:31 IST    │
│ paywall_abandon        ○    —        —       —      —       —        —      —            │
│ ...                                                         [Preview] [Test-send]        │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

**Guardrails:**

- Flow toggles write `email.automation.<flow_key>` (ops, reason, audited). Transactional sends (OTP, password reset, receipt/invoice, credit refund, job failed) **cannot be toggled off** from the console; they are not flows.
- `email.sandbox` (superadmin) makes every send carry `X-Sib-Sandbox: drop`. Staging forces it on regardless of the key.
- Test-send goes only to the acting admin's own email or to addresses on an internal allow-list in code; it uses a fixture context or a chosen tenant's real context (the latter writes `pii.read`).
- Broadcasts: only named server-side segments (no free SQL); recipients filtered by consent and suppressions on the server; the UI requires preview and a sandbox test-send first, then shows the returned `audience_count` and asks the admin to type it before sending; max one broadcast per segment per 48 h (UI guard plus server check added by PLAN-5); every broadcast carries List-Unsubscribe.
- Hard bounces and spam complaints cannot be removed from suppression for 30 days; soft bounces can (superadmin, reason).
- OTP codes are masked in all log views (`\b\d{6}\b` → `••••••` for template `otp`), and PLAN-4 removes them from subjects entirely.

**Endpoints** (defined and implemented by PLAN-4 Task "admin email API", router `backend/app/api/admin_email.py`; PLAN-5 Phase D replaces `require_admin_user` with the role checks below and adds step-up):

| Method | Path | Role (Phase D) | Request | Response |
|---|---|---|---|---|
| GET | `/api/admin/email/flows` | support | — | `[{"flow_key","purpose","enabled","sent_7d","delivered_rate","open_rate","click_rate","bounce_rate","conversions_7d"}]` (proxy opens excluded) |
| PUT | `/api/admin/email/flows/{flow_key}` | ops | `{"enabled": false}` (PLAN-5 adds required `reason`) | writes `email.automation.<flow_key>`; audited in `admin_audit_log` |
| GET | `/api/admin/email/templates/{flow_key}/preview?fixture=default` | support | — | `{"subject","preheader","html","text"}` |
| POST | `/api/admin/email/templates/{flow_key}/test-send` | ops | `{"to":"...","sandbox":true}` | `{"status","message_id"}`; recipient must be the admin's own email or in `EMAIL_TEST_ALLOWLIST` |
| GET | `/api/admin/email/events?email=&event=&flow_key=&cursor=` | support (masked) | — | paginated `email_events` |
| GET | `/api/admin/email/suppressions?cursor=` | support (masked) | — | paginated suppressions |
| DELETE | `/api/admin/email/suppressions/{email}` | superadmin + step-up | `{"reason":"..."}` | sets `lifted_at`, never deletes; PLAN-5 adds 409 `suppression_locked` within 30 days of a hard bounce or spam complaint |
| POST | `/api/admin/email/broadcasts` | superadmin + step-up | `{"segment":"works_contractors_ready","flow_key":"newsletter_issue","subject":"...","scheduled_for":"..."}` | `{"campaign_id","audience_count"}`; audience restricted server-side to `product_updates OR newsletter` consent, minus suppressions |

Email logs (`GET /api/admin/email-logs`, existing, `admin.py:739`) stay in the admin router with OTP masking and a filter-respecting `total`.

### 7.5 System Health, Jobs & Feature Flags (`/admin/health`, `/admin/jobs`, `/admin/flags`)

**Jobs monitor:** reads `jobs` (`be/models/models.py:724-749`). Kinds today: `ingest_document`, `discovery_import` (`be/services/jobs.py:364-365`), `daily_digest`, `daily_reminders` (`:378-379`); added by plans: `ledger_reconcile`, `payment_reconcile`, `ai_dry_run`, `ai_eval_run`, plus PLAN-1/2/4 kinds.

```
┌ Jobs ── queued 2 · running 1 · failed (24 h) 3 · oldest queued 41 s · stuck 0 ─────────────┐
│ Kind              Status   Attempts  Age    Tenant           Last error              Action │
│ ingest_document   failed   3/3       2 h    Shree Infra      ScannedDocumentError…   [Retry][⋯]│
│ daily_digest      done     1/2       6 h    —                —                              │
│ ingest_document   running  1/3       38 s   Kumar Build…     —  (heartbeat 12 s ago)        │
└───────────────────────────────────────────────────────────────────────────────────────────┘
```

- Retry: only `failed` jobs; re-enqueues through the existing `enqueue` path, which gives a fresh attempt budget for finished rows (`be/services/jobs.py:80-110`). Writes `jobs.retry` audit.
- Fail now: `queued` jobs, or `running` jobs whose lock is older than the stale threshold (10 min, `jobs.py:40`). It **runs the kind's `on_failure` hook**, so an ingest job refunds the read exactly as a natural final failure would (`jobs.py:226-230, 343-361`). Never kills a healthy running job.
- Known job-system gaps shown as warnings until PLAN-1 fixes them: no per-job timeout (a hung LLM call heartbeats forever), `_finish` does not check `locked_by` (`jobs.py:174-177`), `last_error` wiped on re-enqueue (`jobs.py:96-100`).

**Health page** sections: Database (ping latency, size, connection count), Jobs (above), Scheduler (last digest, reminders, reconcile runs and their status), Providers (from `llm_calls` 1 h window plus breaker state), Integrations (from `integration_events`: ITR calls, errors, last success, spend at ₹0.50 per search, `be/services/tender_feed.py:5`; Brevo send success rate; Razorpay webhook last received and pending orders), Build (git SHA, deployed at), Config (current `config_version`, profile, flags on).

**Flags page:** every `flags.*` key with its reader, current value, last change, and a toggle that requires a reason. `maintenance_mode` and `ai_paused` are red, superadmin only, and require step-up.

**Endpoints:**

| Method | Path | Role | Response |
|---|---|---|---|
| GET | `/api/admin/health` | support | `{"db":{"ok":true,"latency_ms":3,"size_mb":812},"jobs":{"queued":2,"running":1,"failed_24h":3,"oldest_queued_s":41,"stuck":0},"scheduler":{"digest":{"last_run":"...","status":"done"},"reminders":{...},"ledger_reconcile":{...}},"providers":[...],"integrations":{"itr":{"calls_24h":212,"errors_24h":1,"last_ok_at":"...","spend_inr_24h":106.0},"brevo":{"sent_24h":402,"failed_24h":2},"razorpay":{"webhook_last_at":"...","pending_orders":2}},"build":{"sha":"e24c70e","deployed_at":"..."},"config":{"version":1240,"profile":"PRODUCTION_BALANCED","flags_on":["workbench_ui"]}}` |
| GET | `/api/admin/jobs?status=&kind=&tenant_id=&page=` | support | Paged job rows (payload redacted to ids) |
| GET | `/api/admin/jobs/{id}` | support | Full row incl. `last_error`, attempts, lock owner, heartbeat age |
| POST | `/api/admin/jobs/{id}/retry` | ops | `{"status":"queued"}`; 409 `not_failed` |
| POST | `/api/admin/jobs/{id}/fail` | ops | `{"status":"failed","on_failure_ran":true}`; 409 `job_healthy` |
| GET | `/api/admin/flags` | support | `[{"name":"maintenance_mode","enabled":false,"reader":"app.main.maintenance_middleware","version":1100,"updated_at":"..."}]` |
| PUT | `/api/admin/flags/{name}` | ops (superadmin + step-up for `maintenance_mode`, `ai_paused`) | `{"name":"...","enabled":true}` |

`integration_events` writers: `ITRClient._request` (`be/services/tender_feed.py:90`), Brevo send in `email_service` (PLAN-4), Razorpay order/fetch/webhook (`be/api/plans.py`). Retention: 30 days, pruned by the reconcile job.

### 7.6 Security & Audit Trail (`/admin/audit`, `/admin/team`)

**Roles and permissions** (`users.admin_role`; `ADMIN_EMAILS` stays only as a bootstrap that grants `superadmin` to a verified email when **no** superadmin exists):

| Capability | support | ops | finance | superadmin |
|---|---|---|---|---|
| Overview, health, jobs list, flags list, email metrics/logs (masked) | ✓ | ✓ | ✓ | ✓ |
| Tenant search and masked support view, internal notes | ✓ | ✓ | ✓ | ✓ |
| Unmasked PII (audited `pii.read`) | — | ✓ | ✓ | ✓ |
| Job retry / fail, ledger reconcile run, suspend/reactivate, force sign-out | — | ✓ | — | ✓ |
| Refund a charge (step-up) | — | ✓ | ✓ | ✓ |
| Email flow toggles, test-send | — | ✓ | — | ✓ |
| Credit adjustments, ledger repair, pricing and free caps, packs, payment reconcile (step-up) | — | — | ✓ | ✓ |
| Economics (full, by tenant) | — | — | ✓ | ✓ |
| AI profile/stage/prompt/budget, dry-runs, `email.sandbox`, `billing.seller`, `maintenance_mode`, `ai_paused`, broadcast send, suppression lift, admin roles (step-up) | — | — | — | ✓ |

Dependency: `require_admin(min_role: str, step_up: bool = False)` in `be/core/security.py` returns an `AdminActor(user_id, email, role, ip, user_agent, request_id, step_up)`. Role order: `support < ops < finance < superadmin`, except that `ops` and `finance` are siblings (the table above is the source of truth; implement as explicit capability sets, not a linear order).

**Step-up:**

1. `POST /api/admin/step-up/start` → if the admin has TOTP set (`users.admin_totp_secret_enc`), the UI asks for the authenticator code; otherwise a 6-digit OTP is emailed (separate Redis key namespace `admin-stepup:{user_id}`, 5 min TTL, 5 attempts).
2. `POST /api/admin/step-up/verify {"code":"123456"}` → `{"step_up_token":"<JWT su=true, exp 10 min, sub=user, tv=token_version>"}`.
3. Protected writes require header `X-Admin-Step-Up: <token>`. Missing or expired → 401 `{"code":"step_up_required"}`; the UI opens the step-up dialog and retries the original request.
4. TOTP enrolment (`POST /api/admin/totp/enroll` → otpauth URI; `POST /api/admin/totp/confirm`) is strongly recommended because email step-up fails when Brevo is down, which is exactly when the founder needs admin access. The TOTP secret is encrypted with a key derived from `APP_SECRET_KEY` (Fernet).

**Audit writer:** `async def write_admin_audit(db, actor: AdminActor, action: str, *, target_type, target_id, tenant_id, before, after, reason) -> int` in `be/services/admin_audit.py`. It runs in the caller's transaction, takes the advisory lock, computes `prev_hash`/`row_hash`, and **raises** on failure (unlike `audit_service.log_audit_event`, which swallows). Every admin write and every unmasked read calls it.

**Audit page:** filter by actor, action, tenant, date; each row expands to a before/after JSON diff; "Verify chain" runs `GET /api/admin/audit/verify-chain?from=` and reports the first broken link, if any.

| Method | Path | Role | Response |
|---|---|---|---|
| GET | `/api/admin/audit?actor=&action=&tenant_id=&from=&to=&page=` | support (masked) / superadmin | Paged rows; `total` respects filters |
| GET | `/api/admin/audit/verify-chain?from=` | superadmin | `{"checked":1840,"ok":true,"first_broken_id":null}` |
| GET | `/api/admin/team` | superadmin | `[{"user_id":"...","email":"...","admin_role":"ops","totp":true,"last_admin_action_at":"..."}]` |
| PUT | `/api/admin/team/{user_id}` | superadmin + step-up | `{"admin_role":"finance","reason":"..."}`; cannot remove the last superadmin (409 `last_superadmin`) |
| POST | `/api/admin/step-up/start` | any admin | `{"method":"totp"}` or `{"method":"email","sent":true}` |
| POST | `/api/admin/step-up/verify` | any admin | `{"step_up_token":"...","expires_in":600}` |

**Other security fixes folded in:** remove the `ADMIN_EMAILS` list from the bundle and gate the UI on `admin_role` from `/api/auth/me` (fixes the `superadmin` mismatch at `src/pages/Admin.jsx:409`); default `admin_emails` to empty in `be/core/config.py:163`; pass `request` to every audit call; rate-limit `/api/admin/*` (60/min per admin) and the step-up endpoints (5/min).

---

## 8. Payment and credit integrity fixes owned by this plan (S0)

These are listed in the S0 sprint and have no other owner:

| Issue | Evidence | Fix |
|---|---|---|
| Legacy `/api/plans/consume` lets the client choose the stage and daily-pass use, and can unlock stages without running them | `plans.py:273-338` | Return 410 `endpoint_removed`; delete `api.js:722` method |
| Demo checkout mints credits on any non-production env | `plans.py:583-588, 737-739`; `config.py:23` | Allow demo orders only when `app_env == "development"` **and** `allow_demo_checkout` is true; refuse at startup if `app_env` is unset on Render |
| Webhook returns 200 on processing errors, so Razorpay never retries | `plans.py:1053-1056` | Return 500 on unexpected exceptions (signature failures stay 400); idempotency already protects replays |
| Verify fails open when the Razorpay fetch errors | `plans.py:735-736` | Treat fetch failure as "pending": 202 `{"status":"pending"}`; payment reconcile credits it later |
| Fabricated "PAID" invoice for any unknown invoice number | `plans.py:881-890` | 404 `invoice_not_found` |
| `_normalize_pack_credits` ×100 | `plans.py:115-117` | Remove; validate `credits >= 1` as given |
| Retired code packs purchasable | `plans.py:462` | Code `PACK_CONFIG` used only when the DB has **no** active packs at all |
| ₹0 packs | `admin.py:64` | `price_inr > 0` (Phase E: `price_paise >= 100`) |
| "90-Day Validity" promised but never enforced | `plans.py:144, 460`; email `email_service.py` invoice template | Replace copy with the decided 12-month validity now; Phase E adds the nightly `credit_expiry` job that enforces `pricing.credit_validity_days` (365) |
| Signup bonus before email verification | `auth.py:160-191` | Grant `pricing.signup_bonus_credits` on first verified sign-in (OTP/Google) or on email verification |

---

## 9. Admin UI rebuild spec (Phase D)

- New folder `src/screens/admin/`: `AdminLayout.jsx` (left sub-nav, URL tabs), `Overview.jsx`, `Tenants.jsx`, `TenantDetail.jsx`, `Economics.jsx`, `AiRouter.jsx`, `Prompts.jsx`, `DryRuns.jsx`, `Email.jsx`, `Jobs.jsx`, `Health.jsx`, `Flags.jsx`, `Audit.jsx`, `Team.jsx`, `StepUpDialog.jsx`, `admin.css`.
- Data hooks in `src/data/admin.js` (TanStack Query, query keys under `['admin', ...]`); API methods in `src/services/api.js` under `api.admin.*`.
- Use only `src/ui` components (`Button`, `Dialog`, `Sheet`, `Menu`, `TabList`, `Badge`, `Notice`, `EmptyState`, `ErrorState`, `Skeleton`, `useToast`) and tokens; zero inline style objects except dynamic widths; numbers in `.num` with tabular figures, right-aligned.
- Every destructive or money action: `Dialog` with consequence copy, required reason field, and the step-up dialog when the server returns 401 `step_up_required`.
- Errors never render fake data: no fallback plans, no ₹0.00 on fetch error; `ErrorState` with retry instead.
- Phase B (S1) builds the AI console v0, economics v0 and jobs monitor v0 directly in `src/screens/admin/` on the design system, linked from the legacy admin; Phase D moves the rest and deletes `src/pages/Admin.jsx` and `src/components/admin/*`, plus the legacy token aliases (`src/ui/tokens.css:97-123`).
- Mobile: admin is desktop-first; below 1024 px tables become stacked cards; the admin link is reachable from the account menu (fixes the rail-only link, `src/app/AppShell.jsx:94, 119`).

---

## 10. Testing strategy

- Backend: new `backend/tests/test_admin_credits.py`, `test_runtime_config.py`, `test_admin_audit.py`, `test_admin_rbac.py`, `test_admin_economics.py`, `test_admin_jobs.py`, `test_ledger_reconcile.py`, `test_payments_hardening.py`, `test_invoices.py`, following the existing pattern (real local Postgres, `@pytest.mark.asyncio`, `create_app()` + `httpx.ASGITransport`, see `backend/tests/test_credits_metering.py:1-60`).
- Must-have assertions: ledger `SUM == balance` after every admin action and after concurrent charge + adjust; 409 on over-deduction; idempotent replay; `UPDATE`/`DELETE` on `admin_audit_log` raises; a config change is visible to `credits.stage_cost()` after `invalidate()` and within 30 s otherwise; `support` responses contain no raw email; step-up required on money writes; maintenance mode lets the Razorpay webhook through.
- Frontend: Vitest for `src/data/admin.js` helpers (masking display, money formatting, step-up retry wrapper); Playwright smoke for `/admin` load, adjust-credits dialog, flag toggle (PLAN-3 owns the Playwright setup).

---

## 11. Rollout (phases of PLAN-5, aligned to sprints)

| Phase | Sprint | Ships | Acceptance gate |
|---|---|---|---|
| A | S0 | `0005_ledger_integrity`; `credits.admin_adjust`; reconciliation job; dossier field fix; placebo tabs hidden; invented numbers removed; metrics corrected; payment hardening (section 8); OTP masked in logs | Reconciliation shows 0 mismatches on prod after migration; concurrency test green; no hard-coded model or margin text in `src/components/admin/` |
| B | S1 | `0007_runtime_config_admin_audit`; `runtime_config` service; `credits` and `llm_router` read config; `/api/config/public` and `/api/config/flags`; AI console v0; economics v0 (needs PLAN-1 `0006_llm_calls`); jobs monitor v0; flags incl. `maintenance_mode`, `ai_paused` | Changing `pricing.stage_costs.eligibility` in the console changes the next 402 `required`; switching `ai.profile` changes `llm_calls.profile` on the next call; every change has an `admin_audit_log` row with before/after |
| C | S5 | Email console screen on PLAN-4 `/api/admin/email/*`; reason + audit on toggles; broadcast guardrails | Toggling `email.automation.digest_daily` off stops the next 07:30 run; sandbox test-send produces a Brevo message id and no delivery |
| D | S6 | RBAC roles, step-up (TOTP + email), team page, support view with masking, tenant search rebuild, admin UI fully on `src/ui`; delete legacy admin files | `support` cannot call any write endpoint (403 test per route); no `style={{` in `src/screens/admin/` except dynamic sizes |
| E | S7 | `0015_pricing_v2`; pack v2 rows in paise (Single Tender ₹249 = 100 cr, Bidder ₹1,199 = 600, Active ₹2,999 = 1,800, Consultant ₹6,999 = 5,000; GST-incl.; old packs `is_legacy`); `credit_expiry` job (12-month validity, FIFO by grant); sequential GST invoice series and stored invoices; IGST vs CGST+SGST by place of supply; invoice PDF stored | Invoice numbers consecutive per FY under concurrent payments (test); inter-state buyer gets IGST; CA sign-off recorded |

---

## 12. Scores after PLAN-5

| Sub-area | Today | After | What moves it |
|---|---|---|---|
| Backend admin API | 3 | 9 | Correct ledger maths, idempotency, tests on every route |
| Auth / RBAC / audit | 3 | 9 | Role capabilities, step-up with TOTP, append-only hash-chained log |
| Runtime control | 1 | 9 | `runtime_config` read by credits, router, email flows, flags |
| Unit economics visibility | 2 | 9 | `llm_calls` on every call, stage mapping, blended ₹/credit |
| Support operations | 2 | 8 | Masked support view, jobs, refunds, payments, force sign-out |
| Admin UI | 3 | 8 | Rebuilt on the design system, URL routes, no fake data |
| **Overall** | **3** | **9** | |
