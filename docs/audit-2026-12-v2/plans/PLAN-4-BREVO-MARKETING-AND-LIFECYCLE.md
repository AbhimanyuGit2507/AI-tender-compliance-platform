# Brevo Email, Consent & Lifecycle Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make every BidBharo email deliverable, safe, consented and idempotent, then ship the 14-flow lifecycle system (welcome drip → digest → alerts → conversion → retention) on Brevo, driven by our own job queue.

**Architecture:** One `BrevoClient` is the only code that talks to Brevo; sends run as `jobs` rows (`kind='email.send'`) with retry on 429/5xx, gated by suppression, per-purpose consent, frequency caps and quiet hours, and recorded once in `lifecycle_sends`. Brevo webhooks flow back into `email_events` and `email_suppressions`. Templates are Jinja2 (autoescape) + premailer, light 600 px tables with a plain-text twin.

**Tech Stack:** FastAPI, async SQLAlchemy, Postgres (`citext`, `pgcrypto`), existing `jobs` queue + `scheduler.tick` (`backend/app/services/jobs.py`, `scheduler.py`), httpx, Jinja2 (already in `requirements.txt:50`), premailer (new), respx (new, test only), React screens in `src/screens/`.

**Spec:** `docs/audit-2026-12-v2/04-BREVO-EMAIL-AND-LIFECYCLE-ARCHITECTURE.md` (read it first; section numbers below refer to it). Admin email console that consumes Phase B endpoints: `PLAN-5-ADMIN-CONTROL-PLANE.md` Phase C. Runtime flags (`email.sandbox`, `email.automation.<flow_key>`) come from `runtime_config` (PLAN-5 Phase B, migration `0007`).

## Global Constraints

- Verify gate before every commit that ends a task: `backend/.venv/bin/pytest backend/tests/ -q`, `npm test`, `npm run lint`, `npm run build` (CLAUDE.md). Backend suite needs local Postgres from `backend/.env` (~2 min).
- Never run `git stash`, `git reset` or `git checkout`. The tree carries large uncommitted work; change files only with edits.
- Schema changes: Alembic revision `backend/alembic/versions/0014_email_lifecycle.py` (`revision = "0014_email_lifecycle"`, `down_revision = "0013_company_profile_v2"`) **and** the same idempotent statements appended to `DEV_SCHEMA_PATCHES` in `backend/app/core/schema_patches.py`. If 0013 has not landed when this runs, set `down_revision` to the current head and note it in the commit.
- **Never put an OTP, reset code, token or password in an email subject or in `email_logs.subject`.**
- No send inside an HTTP request except OTP and password reset.
- Sandbox header is `"headers": {"X-Sib-Sandbox": "drop"}` **inside the JSON body**, never an HTTP header.
- Senders: transactional/alerts `BidBharo <alerts@mail.bidbharo.com>`; marketing `BidBharo <hello@news.bidbharo.com>`; `replyTo` `support@bidbharo.com`. Brand text "BidBharo" only; "BidKaro" must not appear in any template.
- Links use `settings.public_app_url` (`https://bidbharo.com`, `backend/app/core/config.py:59`); `frontend_url` / `localhost` must not appear in any template.
- Quiet hours for `mkt`: 21:00–08:00 IST. Caps: 1 `mkt`/day, 3 `mkt`/7 days.
- Flow keys (exact): `welcome_d0`, `setup_d2`, `setup_d5`, `free_read_nudge`, `digest_daily`, `alert_corrigendum`, `alert_closing_48h`, `alert_instrument_expiry`, `alert_refund_due`, `paywall_abandon`, `low_credits`, `topup_receipt`, `result_prompt`, `winback_d14`. Transactional keys: `otp`, `password_reset`, `password_changed`, `credit_refund`, `job_failed`, `login_alert`.
- Consent purposes (exact): `service_alerts` (default on), `product_updates` (default off), `newsletter` (default off, double opt-in).
- Webhook auth: bearer `BREVO_WEBHOOK_TOKEN` + source CIDRs `1.179.112.0/20`, `172.246.240.0/20` (`BREVO_WEBHOOK_CIDRS`). No HMAC exists at Brevo.
- New env vars: `BREVO_WEBHOOK_TOKEN`, `BREVO_WEBHOOK_CIDRS`, `BREVO_SENDER_TX_EMAIL`, `BREVO_SENDER_MKT_EMAIL`, `BREVO_REPLY_TO`, `EMAIL_TRANSPORT` (`brevo`|`smtp`), `EMAIL_TEST_ALLOWLIST`, `SMTP_HOST`, `SMTP_PORT`. Add to `render.yaml` with `sync: false` where secret.
- Tests mock Brevo with `respx`; no test may reach `api.brevo.com`.

## Review Focus

1. **Brevo down or 401 (IP allow-list) during OTP** — user must get a clear "Couldn't send the code — use Google sign-in or try in a minute" (HTTP 503, not 500), and the failure must be visible in admin; test `test_otp_send_brevo_401_returns_503_with_google_hint` in Task A5.
2. **Webhook-first Razorpay capture (browser closed)** — user must still receive exactly one receipt; test `test_webhook_capture_sends_single_receipt_then_verify_does_not_duplicate` in Task A8.
3. **Same webhook payload delivered twice / batched array with mixed events** — one `email_events` row per (message_id, event, ts), suppression applied once; test `test_webhook_duplicate_and_batched_payloads_idempotent` in Task B4.
4. **User unsubscribes from marketing but still has saved searches** — digest keeps arriving (service purpose), marketing stops; test `test_marketing_withdrawal_keeps_service_alerts` in Task B5.
5. **Scheduler missed a day (instance asleep)** — instrument and closing alerts still fire once on the next run via `<=` thresholds and dedupe; test `test_instrument_expiry_catches_missed_day_once` in Task A9.

---

## Phase A — S0 hotfixes (ship in week 1, before any lifecycle mail)

### Task A1: Production startup guard and honest dev fallback

**Files:**
- Modify: `backend/app/core/config.py:155-185` (settings validator)
- Modify: `backend/app/services/email_service.py:143-236` (`_send_brevo_email`)
- Test: `backend/tests/test_email_hotfixes.py` (new)

**Interfaces:**
- Produces: `Settings.email_enabled: bool` property (`bool(brevo_api_key)`); `_send_brevo_email(...)` returns `{"success": False, "status": "not_configured"}` when key empty and `app_env != "development"`.

- [ ] **Step 1: Write failing tests**

```python
def test_production_settings_require_brevo_key(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production"); monkeypatch.setenv("BREVO_API_KEY", "")
    with pytest.raises(ValueError, match="BREVO_API_KEY"):
        Settings()

async def test_empty_key_outside_development_is_failure(monkeypatch):
    svc = email_service_with(app_env="staging", brevo_api_key="")
    res = await svc._send_brevo_email(to_email="a@b.in", subject="s", html_content="<p>x</p>", template_type="welcome")
    assert res["success"] is False and res["status"] == "not_configured"
```

- [ ] **Step 2:** `backend/.venv/bin/pytest backend/tests/test_email_hotfixes.py -q` → FAIL.
- [ ] **Step 3:** Add the `model_validator` check (production + empty key → `ValueError("BREVO_API_KEY is required in production")`); change the dev fallback to return failure unless `app_env == "development"`.
- [ ] **Step 4:** Re-run → PASS.
- [ ] **Step 5:** Commit `fix(email): fail closed when Brevo key missing outside development`.

### Task A2: Brand, sender, replyTo, public links, escaping

**Files:**
- Modify: `backend/app/core/config.py:156-159` (defaults `brevo_sender_email="alerts@mail.bidbharo.com"`, `brevo_sender_name="BidBharo"`, add `brevo_reply_to="support@bidbharo.com"`)
- Modify: `backend/app/services/email_service.py` — shell `:267-352` (BidBharo text, support@bidbharo.com), links at `:443,478,517,650,694,736,779` and `send_opt_in_confirmation_email` `:922-962` → `settings.public_app_url`; `html.escape` every interpolated value in templates 2–11; payload `:176-184` adds `replyTo` and a `textContent` built by `html_to_text(html: str) -> str`
- Test: `backend/tests/test_email_hotfixes.py`

**Interfaces:**
- Produces: `html_to_text(html: str) -> str` in `email_service.py` (strip tags, keep link URLs in parentheses).

- [ ] **Step 1: Failing tests**

```python
@pytest.mark.parametrize("sender", ALL_TEMPLATE_SENDERS)  # list of (method_name, kwargs) for templates 2-11
async def test_templates_have_no_localhost_or_old_brand(sender, captured_brevo):
    await call(sender)
    body = captured_brevo.last_json
    assert "localhost" not in body["htmlContent"] and "BidKaro" not in body["htmlContent"]
    assert body["replyTo"]["email"] == "support@bidbharo.com"
    assert body["textContent"].strip()

async def test_welcome_escapes_company_name(captured_brevo):
    await svc.send_welcome_email(to_email="a@b.in", company_name='<a href="http://evil">x</a>', credits=25)
    assert "&lt;a href=" in captured_brevo.last_json["htmlContent"]
```

`captured_brevo` fixture: `respx.post("https://api.brevo.com/v3/smtp/email").mock(return_value=httpx.Response(201, json={"messageId": "<m1@x>"}))` and exposes the last request JSON.

- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement the changes listed in Files.
- [ ] **Step 4:** Run → PASS; also `grep -n "localhost\|BidKaro\|bidkaro" backend/app/services/email_service.py` → no output.
- [ ] **Step 5:** Commit `fix(email): BidBharo sender, replyTo, public links, escaped templates, text part`. Add `respx>=0.21` to `backend/requirements-dev.txt` (create if absent) in this commit.

### Task A3: OTP out of subject, separate namespaces, cooldown, constant-time compare

**Files:**
- Modify: `backend/app/services/email_service.py:37-140, 355-387` (`save_otp`, `verify_otp`, `send_otp_email`)
- Modify: `backend/app/api/auth.py:470-496` (`send_otp`), `:777-845` (`forgot_password`, `reset_password`)
- Test: `backend/tests/test_email_hotfixes.py`

**Interfaces:**
- Produces: `save_otp(email: str, code: str, purpose: Literal["login","reset"]) -> None`, `verify_otp(email: str, code: str, purpose: Literal["login","reset"]) -> tuple[bool, str]`, `otp_cooldown_ok(email: str, purpose) -> tuple[bool, int]` (seconds remaining); keys `otp:{purpose}:{email_lower}`, `otp_cd:{purpose}:{email_lower}` (30 s), `otp_day:{purpose}:{email_lower}:{YYYY-MM-DD}` (max 10).

- [ ] **Step 1: Failing tests**

```python
async def test_otp_subject_never_contains_code(captured_brevo):
    await svc.send_otp_email("a@b.in", "483920")
    assert "483920" not in captured_brevo.last_json["subject"]
    assert captured_brevo.last_json["subject"] == "Your BidBharo sign-in code"

async def test_login_otp_cannot_reset_password(client):
    await svc.save_otp("a@b.in", "111111", purpose="login")
    r = await client.post("/api/auth/reset-password", json={"email": "a@b.in", "otp": "111111", "new_password": "N3w-pass-123"})
    assert r.status_code == 400

async def test_otp_send_cooldown_per_recipient(client, captured_brevo):
    assert (await client.post("/api/auth/otp/send", json={"email": "a@b.in"})).status_code == 200
    r = await client.post("/api/auth/otp/send", json={"email": "a@b.in"})
    assert r.status_code == 429 and r.json()["detail"]["code"] == "otp_cooldown"

async def test_forgot_password_unknown_email_same_response(client):
    known = await client.post("/api/auth/forgot-password", json={"email": KNOWN})
    unknown = await client.post("/api/auth/forgot-password", json={"email": "nobody@x.in"})
    assert known.status_code == unknown.status_code == 200 and known.json() == unknown.json()
```

- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement; compare codes with `hmac.compare_digest`; one-time rewrite of stored subjects: add to `DEV_SCHEMA_PATCHES` and to migration 0014 `UPDATE email_logs SET subject='Your BidBharo sign-in code' WHERE template_type='otp'` (for S0 deploy, run it as a data fix in `backend/scripts/scrub_otp_subjects.py`).
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `fix(auth): OTP not in subject, login/reset namespaces, per-recipient cooldown`.

### Task A4: Decouple digest from marketing consent; fix opt-in defaults

**Files:**
- Modify: `backend/app/api/auth.py:57,68,86` (`marketing_opt_in: bool = False`), `:178-180, 412-414, 555-557` (set `tender_alerts_opt_in=True` independently)
- Modify: `src/screens/public/SignIn.jsx:44, 297-302` (two lines: pre-ticked "Tender alerts I set up …" + unticked "Product updates and tips")
- Modify: `backend/scripts/backfill_tender_alerts.py` (new): sets `tender_alerts_opt_in=true` for users with ≥1 `saved_searches.email_digest=true`
- Test: `backend/tests/test_email_hotfixes.py`, `src/screens/public/SignIn.test.jsx`

**Interfaces:**
- Produces: signup request fields `marketing_opt_in: bool = False`, `tender_alerts_opt_in: bool = True`.

- [ ] **Step 1: Failing tests**

```python
async def test_signup_without_consent_fields_defaults_marketing_off_alerts_on(client):
    r = await client.post("/api/auth/register", json={"email": "n@b.in", "password": "Pw-123456", "company_name": "N"})
    u = await get_user("n@b.in")
    assert u.marketing_opt_in is False and u.tender_alerts_opt_in is True

async def test_digest_sent_when_marketing_off(db, fake_feed, captured_brevo):
    user = await make_user(marketing_opt_in=False, tender_alerts_opt_in=True); await make_saved_search(user, email_digest=True)
    res = await run_daily_digest()
    assert res["sent"] == 1
```

```jsx
it('shows separate alert and marketing consent with alerts pre-ticked', () => {
  render(<SignIn mode="signup" />)
  expect(screen.getByLabelText(/tender alerts i set up/i)).toBeChecked()
  expect(screen.getByLabelText(/product updates/i)).not.toBeChecked()
})
```

- [ ] **Step 2:** Run both suites → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run → PASS.
- [ ] **Step 5:** Commit `fix(email): service alerts independent of marketing consent; marketing defaults off`.

### Task A5: OTP send failure surfaces as 503 with alternative

**Files:**
- Modify: `backend/app/api/auth.py:485-489, 802-806`
- Modify: `src/screens/public/SignIn.jsx:115-127` (show code `email_unavailable` copy + highlight Google button)
- Test: `backend/tests/test_email_hotfixes.py`

- [ ] **Step 1: Failing test**

```python
async def test_otp_send_brevo_401_returns_503_with_google_hint(client):
    respx.post(BREVO_SEND).mock(return_value=httpx.Response(401, json={"code": "unauthorized", "message": "unrecognised IP address"}))
    r = await client.post("/api/auth/otp/send", json={"email": "a@b.in"})
    assert r.status_code == 503 and r.json()["detail"]["code"] == "email_unavailable"
    assert "Google" in r.json()["detail"]["message"]
```

- [ ] **Step 2–4:** FAIL → implement (two inline retries ≤6 s on 429/5xx only; 401/403 no retry; log `brevo_auth_failure` at error level) → PASS.
- [ ] **Step 5:** Commit `fix(auth): OTP send failures return 503 email_unavailable`.

### Task A6: Newsletter: rate limit, double opt-in, tokenized unsubscribe

**Files:**
- Create: `backend/app/services/email/tokens.py`
- Modify: `backend/app/api/newsletter.py:49-161`
- Modify: `backend/app/main.py:157-211` (rate-limit middleware covers `/api/newsletter/subscribe`: 3/hour/IP)
- Test: `backend/tests/test_newsletter_security.py` (new)

**Interfaces:**
- Produces: `make_token(subject: str, purpose: str, ttl_days: int = 180, salt: str = "") -> str`, `read_token(token: str, purpose: str, salt_lookup: Callable[[str], str]) -> str` (returns subject id/email or raises `InvalidToken`). HMAC-SHA256 with `settings.app_secret_key`, base64url, includes `exp`.
- Endpoints: `POST /api/newsletter/subscribe` → 202 `{"status":"pending_confirmation"}`; `GET /api/newsletter/confirm?token=` → 200; `POST /api/newsletter/unsubscribe` body `{"token": "..."}` (email-only body → 400).

- [ ] **Step 1: Failing tests**

```python
async def test_subscribe_sends_confirmation_not_subscription(client, captured_brevo):
    r = await client.post("/api/newsletter/subscribe", json={"email": "x@y.in", "name": "<b>X</b>"})
    assert r.status_code == 202
    assert "&lt;b&gt;X&lt;/b&gt;" in captured_brevo.last_json["htmlContent"]
    assert (await get_subscriber("x@y.in")).is_active is False

async def test_unsubscribe_requires_valid_token(client):
    assert (await client.post("/api/newsletter/unsubscribe", json={"email": "victim@y.in"})).status_code == 400

async def test_subscribe_rate_limited(client):
    for _ in range(3): await client.post("/api/newsletter/subscribe", json={"email": f"{_}@y.in"})
    assert (await client.post("/api/newsletter/subscribe", json={"email": "4@y.in"})).status_code == 429
```

- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `fix(newsletter): double opt-in, rate limit, token-only unsubscribe`.

### Task A7: Remove manual spam endpoints

**Files:**
- Modify: `backend/app/api/plans.py:340-424` (delete `trigger-expiry-check` and `check-low-balance` routes; low-credit and expiry become flows in Phase B)
- Modify: `src/services/api.js:379-383` (delete unused methods)
- Test: `backend/tests/test_email_hotfixes.py`

- [ ] **Step 1:** `async def test_manual_email_trigger_routes_removed(client): assert (await client.post("/api/plans/check-low-balance")).status_code == 404`
- [ ] **Step 2–4:** FAIL → delete → PASS.
- [ ] **Step 5:** Commit `fix(plans): remove user-triggerable email endpoints`.

### Task A8: Receipt on the webhook path, exactly once

**Files:**
- Modify: `backend/app/api/plans.py:643-843` (verify) and `:933-1056` (webhook): both call `send_receipt_once(db, order: PaymentOrder) -> bool`
- Create: `backend/app/services/email/receipts.py`
- Test: `backend/tests/test_razorpay_endpoints.py` (extend)

**Interfaces:**
- Produces: `send_receipt_once(db, order) -> bool` — inserts `email_logs` marker with `template_type='payment_invoice'` keyed by `order.order_id` (unique partial index `uq_email_logs_receipt_order` on `(template_type, related_id)`; add `related_id TEXT` to `email_logs` in DEV_SCHEMA_PATCHES + migration 0014; in S0 ship the column via a small `0005`-adjacent patch only if 0005 is not yet merged — otherwise include in 0005 and note it), sends after commit; returns False if already sent.

- [ ] **Step 1:** Failing test:

```python
async def test_webhook_capture_sends_single_receipt_then_verify_does_not_duplicate(client, captured_brevo, paid_order_webhook_payload):
    await post_signed_webhook(client, paid_order_webhook_payload)
    await client.post("/api/plans/razorpay/verify-payment", json=VERIFY_BODY_FOR_SAME_ORDER, headers=AUTH)
    receipts = [c for c in captured_brevo.calls if "Receipt" in c.json["subject"]]
    assert len(receipts) == 1
```

- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `fix(payments): send receipt once from verify or webhook`.

### Task A9: Reminders robustness

**Files:**
- Modify: `backend/app/services/reminders.py:43-133`
- Test: `backend/tests/test_phase2.py` (extend)

**Interfaces:**
- `collect(db, today)` uses thresholds `left <= n` with dedupe key `…:{n}` per threshold (30/7/0 for docs and instruments, 3/1 for closing); titles truncated with `_title(s: str) -> str` to 255 chars (ellipsis); notification rows marked `emailed_at` (add nullable `notifications.emailed_at TIMESTAMPTZ` via DEV_SCHEMA_PATCHES now, migration 0014 later) and only rows with `emailed_at IS NULL` are emailed, so a failed send retries next run.

- [ ] **Step 1: Failing tests**

```python
async def test_instrument_expiry_catches_missed_day_once(db):
    inst = await make_instrument(expires_on=today + timedelta(days=6))   # 7-day threshold missed yesterday
    first = await collect(db, today); second = await collect(db, today)
    assert sum(1 for r in first if r["dedupe_key"] == f"inst-exp:{inst.id}:7") == 1
    assert not any(r["dedupe_key"] == f"inst-exp:{inst.id}:7" for r in await new_rows_after(second))

async def test_long_filename_does_not_abort_run(db):
    await make_company_doc(filename="x" * 500 + ".pdf", expiry_date=today)
    res = await run_daily_reminders()
    assert res["created"] >= 1

async def test_failed_reminder_email_retried_next_run(db, brevo_500_then_201):
    await run_daily_reminders(); await run_daily_reminders()
    assert brevo_500_then_201.call_count == 2
```

- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `fix(reminders): catch missed days, truncate titles, retry failed emails`.

### Task A10: Phase A ops checklist (no code; owner: founder)

- [ ] Brevo → Security: add prod egress IP or disable IP blocking; send a test OTP from prod (`docs/ROADMAP_STATUS.md:23`).
- [ ] Authenticate `mail.bidbharo.com` and `news.bidbharo.com` in Brevo (SPF `include:spf.brevo.com`, two DKIM CNAMEs, `brevo-code` TXT); DMARC `_dmarc.bidbharo.com` `p=none; rua=mailto:dmarc@bidbharo.com` (04 §3 rows 1–6).
- [ ] Set `BREVO_SENDER_TX_EMAIL`, `BREVO_REPLY_TO`, `BREVO_API_KEY` on the host; confirm startup succeeds.
- [ ] Gmail "Show original" on a prod OTP: SPF PASS, DKIM PASS, DMARC PASS.

---

## Phase B — S5 lifecycle system

### Task B1: Migration `0014_email_lifecycle`

**Files:**
- Create: `backend/alembic/versions/0014_email_lifecycle.py`
- Modify: `backend/app/core/schema_patches.py` (append identical statements)
- Modify: `backend/app/models/models.py` (ORM classes `EmailEvent`, `EmailSuppression`, `ConsentEvent`, `EmailPreferences`, `LifecycleSend`, `EmailCampaign`; new `User` columns)
- Test: `backend/tests/test_migrations.py` (extend)

DDL: exactly 04 §4.1–4.7, plus table `email_campaigns` (id uuid PK, brevo_campaign_id bigint, segment text, flow_key text, subject text, audience_count int, status text check in ('draft','scheduled','sent','cancelled'), scheduled_for timestamptz, created_by uuid, created_at timestamptz default now()) for PLAN-5 Phase C campaign guardrails, plus `CREATE EXTENSION IF NOT EXISTS citext`, `CREATE EXTENSION IF NOT EXISTS pgcrypto`, `ALTER TABLE email_logs ADD COLUMN IF NOT EXISTS related_id TEXT`, `ALTER TABLE notifications ADD COLUMN IF NOT EXISTS emailed_at TIMESTAMPTZ`, backfill of `email_preferences` and `consent_events` (`channel='migration_backfill'`, `notice_version='pre-2026-12-15'`). Downgrade drops the six tables and the added columns.

- [ ] **Step 1:** Failing test

```python
async def test_0014_creates_lifecycle_tables_and_backfills(db_after_upgrade):
    tables = await table_names(db_after_upgrade)
    assert {"email_events","email_suppressions","consent_events","email_preferences","lifecycle_sends","email_campaigns"} <= tables
    assert await scalar("SELECT count(*) FROM email_preferences") == await scalar("SELECT count(*) FROM users WHERE NOT is_anonymous")
    assert await column_default("users", "marketing_opt_in") == "false"
```

- [ ] **Step 2–4:** FAIL → write migration + patches + models → PASS (`backend/.venv/bin/alembic upgrade head` on a scratch DB, then `downgrade -1`, then `upgrade head`).
- [ ] **Step 5:** Commit `feat(db): 0014 email lifecycle tables`.

### Task B2: `BrevoClient`

**Files:**
- Create: `backend/app/services/email/__init__.py`, `backend/app/services/email/brevo_client.py`, `backend/app/services/email/types.py`
- Test: `backend/tests/email/test_brevo_client.py`

**Interfaces:**
- Produces:
  - `@dataclass OutboundEmail(to: str, to_name: str | None, sender_kind: Literal["tx","mkt"], subject: str, html: str, text: str, tags: list[str], flow_key: str, headers: dict[str,str], idempotency_key: str)`
  - `@dataclass SendResult(ok: bool, message_id: str | None, status: Literal["sent","sandbox","rejected","retryable"], http_status: int | None, error: str | None)`
  - `class BrevoClient: async def send(self, msg: OutboundEmail) -> SendResult; async def upsert_contacts(self, batch: list[dict]) -> dict; async def delete_contact(self, email: str) -> None`
  - `def get_brevo_client() -> BrevoClient` (process singleton with one `httpx.AsyncClient`)
- Rules: sandbox header in body when `runtime_config.get("email.sandbox")` or `app_env != "production"` or recipient not in `EMAIL_TEST_ALLOWLIST` outside prod; 429/5xx/timeout → `status="retryable"`; 4xx → `"rejected"`; `EMAIL_TRANSPORT=smtp` → aiosmtplib to Mailpit.

- [ ] **Step 1: Failing tests**

```python
async def test_sandbox_header_inside_json_body_outside_production(respx_mock):
    route = respx_mock.post(BREVO_SEND).mock(return_value=httpx.Response(201, json={"messageId": "<m@x>"}))
    res = await client_for(app_env="staging").send(make_msg())
    body = json.loads(route.calls.last.request.content)
    assert body["headers"]["X-Sib-Sandbox"] == "drop"
    assert "X-Sib-Sandbox" not in route.calls.last.request.headers
    assert res.status == "sandbox"

async def test_marketing_send_has_one_click_unsubscribe_headers(respx_mock):
    route = respx_mock.post(BREVO_SEND).mock(return_value=httpx.Response(201, json={"messageId": "<m@x>"}))
    await client_for(app_env="production").send(make_msg(sender_kind="mkt"))
    h = json.loads(route.calls.last.request.content)["headers"]
    assert h["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click" and "https://bidbharo.com/api/email-preferences/unsubscribe?token=" in h["List-Unsubscribe"]

@pytest.mark.parametrize("code,status", [(429, "retryable"), (503, "retryable"), (400, "rejected"), (401, "rejected")])
async def test_status_classification(respx_mock, code, status):
    respx_mock.post(BREVO_SEND).mock(return_value=httpx.Response(code, json={}))
    assert (await client_for(app_env="production").send(make_msg())).status == status

async def test_payload_has_text_tags_reply_to(respx_mock): ...  # asserts textContent, tags == ["mkt","winback_d14"], replyTo
```

- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `feat(email): BrevoClient with sandbox, retry classification, unsubscribe headers`.

### Task B3: Template package

**Files:**
- Create: `backend/app/services/email/render.py`, `backend/app/services/email/templates/base.html.j2`, `base.txt.j2`, `blocks/{header,hero,verdict_pill,tender_card,fact_row,checklist,cta,credit_meter,footer}.html.j2`, `flows/<flow_key>.{html,txt}.j2` + `flows/<flow_key>.yaml` for all 14 flows and 6 transactional keys
- Create: `backend/app/services/email/preview.py` (`python -m app.services.email.preview <flow_key> --fixture default`)
- Test: `backend/tests/email/test_templates.py`, snapshots in `backend/tests/email/snapshots/`
- Add `premailer>=3.10` to `backend/requirements.txt`

**Interfaces:**
- Produces: `render_email(flow_key: str, ctx: dict, purpose: Literal["tx","service_alerts","product_updates","newsletter"], unsubscribe_token: str | None) -> RenderedEmail(subject: str, preheader: str, html: str, text: str, tags: list[str])`. Subjects/preheaders come from each `flows/<flow_key>.yaml` and use the exact copy in 04 §10.

- [ ] **Step 1: Failing tests**

```python
@pytest.mark.parametrize("flow_key", ALL_FLOW_KEYS + TX_KEYS)
def test_every_template_renders_escaped_with_text_and_footer(flow_key):
    out = render_email(flow_key, fixture(flow_key, company_name="<script>x</script>"), purpose_for(flow_key), "tok")
    assert "<script>x</script>" not in out.html and out.text.strip()
    assert "localhost" not in out.html and "BidKaro" not in out.html
    if flow_key not in ("otp", "password_reset"):
        assert "/email-preferences?token=tok" in out.html

def test_digest_renders_verdict_pills_with_estimate_label():
    out = render_email("digest_daily", fixture("digest_daily"), "service_alerts", "tok")
    assert "Likely eligible" in out.html and "Estimate" in out.html and "action=read" in out.html

def test_otp_subject_constant():
    assert render_email("otp", {"code": "123456"}, "tx", None).subject == "Your BidBharo sign-in code"
```

- [ ] **Step 2–4:** FAIL → implement (Jinja2 `Environment(autoescape=select_autoescape(["html","j2"]))`, premailer `transform(html, remove_classes=False)`, tokens from 04 §11) → PASS; update snapshots with `--snapshot-update` only after visual check via `preview.py`.
- [ ] **Step 5:** Commit `feat(email): Jinja2 template system with 20 flow templates`.

### Task B4: Webhook receiver

**Files:**
- Create: `backend/app/api/webhooks_brevo.py` (router prefix `/api/webhooks`), `backend/app/services/email/events.py`
- Modify: `backend/app/main.py` (include router), `backend/app/core/config.py` (`brevo_webhook_token`, `brevo_webhook_cidrs`)
- Test: `backend/tests/email/test_webhook_brevo.py`, fixtures `backend/tests/fixtures/brevo/*.json` (one per payload event)
- Create: `backend/scripts/brevo_webhook_replay.py`

**Interfaces:**
- Produces: `POST /api/webhooks/brevo` → 200 `{"accepted": n, "duplicates": m}`; 401 bad token; 403 bad source IP; 503 when token unset in production.
- `normalize_event(payload: dict) -> NormalizedEvent(message_id, email, event, reason, link, tags, flow_key, ts_event)` (uses `ts_epoch` ms → UTC; never `date`).
- `apply_side_effects(db, ev: NormalizedEvent) -> None` per the table in 04 §7 (suppression rules, soft-bounce threshold 3 in 7 days, consent withdrawal on spam/unsubscribed, `email_logs.status` update, `users.last_active_at` on click).

- [ ] **Step 1: Failing tests**

```python
async def test_rejects_missing_or_wrong_bearer(client):
    assert (await client.post("/api/webhooks/brevo", json=HARD_BOUNCE)).status_code == 401

async def test_rejects_ip_outside_brevo_ranges(client):
    r = await client.post("/api/webhooks/brevo", json=HARD_BOUNCE, headers={**BEARER, "X-Forwarded-For": "8.8.8.8"})
    assert r.status_code == 403

async def test_hard_bounce_suppresses_and_next_send_skipped(client, db):
    await post_hook(client, HARD_BOUNCE)  # from 1.179.112.10
    assert (await get_suppression(HARD_BOUNCE["email"])).reason == "hard_bounce"
    assert (await dispatch_flow("welcome_d0", user_with(HARD_BOUNCE["email"]))).status == "skipped_suppressed"

async def test_webhook_duplicate_and_batched_payloads_idempotent(client, db):
    await post_hook(client, [DELIVERED, HARD_BOUNCE, DELIVERED]); await post_hook(client, [HARD_BOUNCE])
    assert await count_events(HARD_BOUNCE["message-id"]) == 2   # delivered + hard_bounce

async def test_three_soft_bounces_in_7_days_suppress(client, db): ...
async def test_spam_withdraws_marketing_consent_only(client, db):
    await post_hook(client, SPAM)
    prefs = await get_prefs(SPAM["email"])
    assert prefs.product_updates is False and prefs.service_alerts is True
    assert (await last_consent_event(SPAM["email"])).channel == "brevo_webhook"
```

- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `feat(email): Brevo webhook receiver with suppression and consent side effects`.
- [ ] **Step 6 (ops):** Create the two Brevo webhooks (`type: transactional` events `["sent","delivered","hardBounce","softBounce","blocked","spam","invalid","deferred","click","opened","uniqueOpened","unsubscribed"]`, `batched: true`, bearer auth; and `type: marketing` for `unsubscribed`,`spam`); replay fixtures against staging with `scripts/brevo_webhook_replay.py`.

### Task B5: Consent service + preference center

**Files:**
- Create: `backend/app/services/email/consent.py`, `backend/app/api/email_preferences.py`
- Create: `src/screens/public/EmailPreferences.jsx` (route `/email-preferences`, public, token in query) ; Modify `src/App.jsx` (route), `src/screens/Settings.jsx:12-25, 82-134` (three purpose toggles + digest hour + per-flow mutes + "Last 10 emails")
- Test: `backend/tests/email/test_consent.py`, `src/screens/public/EmailPreferences.test.jsx`

**Interfaces:**
- Produces:
  - `async def set_consent(db, *, user_id, email, purpose, granted: bool, channel: str, ip: str | None, ua: str | None) -> None` (writes `consent_events`, updates `email_preferences`, mirrors legacy `users.*_opt_in` columns, enqueues `brevo.contact_sync`)
  - `async def can_send(db, user_id, flow_key) -> tuple[bool, str | None]` (purpose by flow, `muted_flows`, suppression scope)
  - `GET /api/email-preferences?token=` → `{"email_masked","service_alerts","product_updates","newsletter","digest_hour_ist","muted_flows"}`; `PATCH /api/email-preferences?token=` body subset; `POST /api/email-preferences/unsubscribe?token=` (RFC 8058 one-click: form body `List-Unsubscribe=One-Click`, returns 200 with no login); authenticated equivalents `GET/PATCH /api/me/email-preferences`.
  - Legal notice version constant `PRIVACY_NOTICE_VERSION = "privacy-2026-12-15"` in `backend/app/core/config.py` and `src/lib/site.js`.

- [ ] **Step 1: Failing tests**

```python
async def test_marketing_withdrawal_keeps_service_alerts(client, db):
    tok = make_token(str(USER.id), "product_updates")
    assert (await client.post(f"/api/email-preferences/unsubscribe?token={tok}", data={"List-Unsubscribe": "One-Click"})).status_code == 200
    p = await get_prefs(USER.email)
    assert p.product_updates is False and p.service_alerts is True
    assert (await can_send(db, USER.id, "digest_daily"))[0] is True
    assert (await can_send(db, USER.id, "winback_d14")) == (False, "consent")

async def test_tampered_token_rejected(client): ...   # 400
async def test_consent_event_records_notice_version_ip(client, db): ...
```

```jsx
it('updates preferences without login using the token', async () => { /* msw: GET then PATCH; asserts toggle off sends PATCH {product_updates:false} */ })
```

- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `feat(email): consent ledger and tokenized preference center`.

### Task B6: Dispatcher (gates, caps, quiet hours, idempotency) on the jobs queue

**Files:**
- Create: `backend/app/services/email/dispatcher.py`
- Modify: `backend/app/services/jobs.py:368-379` (register handlers `email.send`, `lifecycle.tick`, `brevo.contact_sync`, `brevo.contact_sync_all`)
- Modify: `backend/app/services/scheduler.py:58-78` (hourly `lifecycle:YYYY-MM-DDTHH`, nightly `contactsync:YYYY-MM-DD` at 02:00 IST)
- Test: `backend/tests/email/test_dispatcher.py`

**Interfaces:**
- Produces:
  - `async def queue_flow(db, *, flow_key: str, user_id: UUID, dedupe_key: str, ctx: dict, scheduled_for: datetime | None = None) -> LifecycleSend | None` (inserts `lifecycle_sends` `ON CONFLICT DO NOTHING`, enqueues job `email.send` with `dedupe_key=f"{flow_key}:{user_id}:{dedupe_key}"`; returns None on conflict)
  - `async def handle_email_send(payload: dict, ctx) -> None` (job handler: re-checks `email.automation.<flow_key>` flag, `can_send`, quiet hours, caps; renders; `BrevoClient.send`; `retryable` → raise to let jobs retry with backoff 30/60/120 s, `max_attempts=4`; terminal states written to `lifecycle_sends.status`)
  - `def in_quiet_hours(now_ist: datetime, kind: Literal["mkt","alert","tx"], urgent_hours_left: float | None) -> bool`
  - `async def over_cap(db, user_id, now) -> bool` (1 mkt/day, 3 mkt/7 d)
  - Holdout: `is_holdout(user_id, flow_key) -> bool` = `int(sha256(f"{user_id}:{flow_key}").hexdigest(),16) % 10 == 0` for `mkt` flows → status `skipped_holdout`.

- [ ] **Step 1: Failing tests**

```python
async def test_queue_flow_is_idempotent(db):
    a = await queue_flow(db, flow_key="welcome_d0", user_id=U, dedupe_key="welcome_d0", ctx={})
    b = await queue_flow(db, flow_key="welcome_d0", user_id=U, dedupe_key="welcome_d0", ctx={})
    assert a is not None and b is None

def test_quiet_hours_roll_marketing_to_morning():
    assert in_quiet_hours(ist(2026,12,16,21,30), "mkt", None) is True
    assert in_quiet_hours(ist(2026,12,16,22,0), "alert", urgent_hours_left=10) is False
    assert in_quiet_hours(ist(2026,12,17,0,30), "alert", urgent_hours_left=20) is True

async def test_marketing_cap_one_per_day(db, captured_brevo): ...   # second mkt flow same day -> skipped_cap
async def test_retryable_brevo_error_retries_then_sends_once(db, brevo_503_then_201): ...  # lifecycle_sends.status == 'sent', 1 sent message
async def test_automation_flag_off_skips(db, runtime_flags): ...    # email.automation.winback_d14 = False -> skipped_flag
```

- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `feat(email): lifecycle dispatcher with consent, caps, quiet hours, holdout`.

### Task B7: Event emitters for flows

**Files:**
- Create: `backend/app/services/lifecycle/events.py`, `backend/app/services/lifecycle/flows.py`
- Modify (call `emit(...)` inside the existing transaction): `backend/app/api/auth.py` (email verified → `welcome_d0`; password changed → `password_changed`; login → set `users.last_login_at`, new-device `login_alert`), `backend/app/core/security.py` (bump `users.last_active_at` at most every 15 min), `backend/app/services/credits.py:194-242` (`refund` → `credit_refund`; balance < `pricing.stage_costs.eligibility` → `low_credits` candidate), `backend/app/services/credits.py:114-125, 372-381` (402 → record `paywall_402` event row in `lifecycle_sends` as `queued` with `scheduled_for=now+3h`, dedupe `paywall_abandon:{tender}:{stage}`; cancelled when a charge for that tender+stage succeeds), `backend/app/api/plans.py` (`payment_captured` → `topup_receipt`, replaces Task A8 direct send), `backend/app/services/jobs.py:343-361` (final ingest failure → `job_failed`), corrigendum detection (`backend/app/services/ingestion.py:1177-1194` and PLAN-2 ITR watch) → `alert_corrigendum`
- Test: `backend/tests/email/test_flow_triggers.py`

**Interfaces:**
- Produces: `async def emit(db, kind: str, *, tenant_id: UUID, user_id: UUID | None, payload: dict) -> None`; `FLOW_RULES: dict[str, FlowRule]` where `FlowRule(flow_key, purpose, sender_kind, dedupe: Callable[[dict], str], delay: timedelta, audience: Callable[[AsyncSession, UUID], Awaitable[bool]])`.

- [ ] **Step 1: Failing tests** (one per trigger; examples)

```python
async def test_paywall_abandon_cancelled_by_successful_charge(db):
    await emit(db, "paywall_402", tenant_id=T, user_id=U, payload={"tender_id": str(TD), "stage": "eligibility"})
    await charge(db, T, "eligibility", tender_id=TD)
    await run_due_sends(now=now()+timedelta(hours=4))
    assert (await get_send(U, "paywall_abandon")).status == "cancelled"

async def test_refund_emits_credit_refund_tx(db): ...
async def test_email_verified_emits_welcome_once(db): ...
async def test_corrigendum_emits_alert_and_notification_same_dedupe(db): ...
```

- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `feat(lifecycle): domain events feed email flows`.

### Task B8: Scheduled flows (`lifecycle.tick` hourly)

**Files:**
- Modify: `backend/app/services/lifecycle/flows.py` (selectors), `backend/app/services/alerts.py:139-236` (digest uses `queue_flow("digest_daily", …)`, honours `email_preferences.digest_hour_ist`, paginates past 10, first-digest copy), `backend/app/services/reminders.py` (instrument/refund alerts via `queue_flow`)
- Test: `backend/tests/email/test_scheduled_flows.py`

**Interfaces:**
- Produces selectors, each `async def select_<flow>(db, now_ist: datetime) -> list[tuple[UUID, str, dict]]` returning `(user_id, dedupe_key, ctx)`: `select_setup_d2`, `select_setup_d5`, `select_free_read_nudge`, `select_alert_closing_48h` (windows (24,48] and (0,24] hours, skip `submitted`), `select_alert_instrument_expiry` (`<=` 30/7/0), `select_alert_refund_due` (≥30/60/90 d), `select_low_credits`, `select_result_prompt` (closing+7 d and +21 d, `bid_stage='submitted'`, no outcome), `select_winback_d14`.
- `profile_readiness(db, tenant_id) -> int` is consumed from PLAN-2 (S4). Until then a local fallback counts 4 checklist items from `company_facts` (turnover ×3 years, ≥1 project, udyam/msme, gstin) → 0/25/50/75/100.

- [ ] **Step 1: Failing tests** (examples)

```python
async def test_closing_48h_two_windows_once_each(db):
    t = await make_tender(closing_at=now()+timedelta(hours=40), bid_stage="preparing")
    assert len(await select_alert_closing_48h(db, now_ist())) == 1
    assert len(await select_alert_closing_48h(db, now_ist()+timedelta(hours=20))) == 1   # second window, different dedupe

async def test_result_prompt_only_for_submitted_without_outcome(db): ...
async def test_winback_requires_prior_read_and_14d_inactivity(db): ...
async def test_digest_respects_user_digest_hour(db): ...
```

- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `feat(lifecycle): scheduled selectors for drip, alerts, conversion, retention`.

### Task B9: Contact sync worker

**Files:**
- Create: `backend/app/services/email/contact_sync.py`
- Create: `backend/scripts/brevo_setup_attributes.py` (idempotently creates attributes from 04 §6.1 via `POST /v3/contacts/attributes/normal/{NAME}` and lists `BB · All users`, `BB · Newsletter`, `BB · Leads`; prints ids to set `BREVO_LIST_ALL_ID` etc.)
- Test: `backend/tests/email/test_contact_sync.py`

**Interfaces:**
- Produces: `async def build_attributes(db, user_id) -> dict[str, Any]` (keys exactly as 04 §6.1; never GSTIN/PAN/turnover); `async def enqueue_contact_sync(db, user_id, reason: str) -> None` (job dedupe 10-min bucket); `async def sync_all(db, since: datetime) -> int` (batches ≤1,000 via `POST /v3/contacts/import` `jsonBody`); withdrawn-all users → `BrevoClient.delete_contact`.
- `lifecycle_stage(attrs: dict, now: datetime) -> str` per 04 §6.1 order.

- [ ] **Step 1: Failing tests**

```python
async def test_attributes_exclude_sensitive_fields(db):
    attrs = await build_attributes(db, U)
    assert {"GSTIN","PAN","TURNOVER"}.isdisjoint(attrs) and "CREDITS_BALANCE" in attrs and "LIFECYCLE_STAGE" in attrs

def test_lifecycle_stage_precedence():
    assert lifecycle_stage({"HAS_PAID": True, "LAST_ACTIVE_AT": days_ago(20)}, now()) == "churn_risk"
    assert lifecycle_stage({"ELIGIBILITY_RUNS": 1, "HAS_PAID": False, "LAST_ACTIVE_AT": days_ago(1)}, now()) == "activated"

async def test_sync_all_batches_under_1000(respx_mock, db_with_2500_users):
    route = respx_mock.post("https://api.brevo.com/v3/contacts/import").mock(return_value=httpx.Response(202, json={"processId": 1}))
    await sync_all(db, since=EPOCH)
    assert route.call_count == 3

async def test_withdrawn_all_user_deleted_from_brevo(respx_mock, db): ...   # DELETE /v3/contacts/{url-encoded email}
```

- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `feat(email): Brevo contact attribute sync`.

### Task B10: Admin email API (consumed by PLAN-5 Phase C)

Ownership: this task creates `backend/app/api/admin_email.py` and its endpoints. PLAN-5 Task C1 then extends the same file with campaign guardrails (count match, 48 h cooldown, step-up, 30-day hard-bounce lock) and builds the screen; it does not create a second router.

**Files:**
- Create: `backend/app/api/admin_email.py` (router prefix `/api/admin/email`, dependency `require_admin_user` now; PLAN-5 Phase D swaps in role checks `support` read / `ops` write)
- Test: `backend/tests/email/test_admin_email.py`

**Interfaces (exact paths; PLAN-5 builds the screens):**
- `GET /api/admin/email/flows` → `[{flow_key, purpose, enabled, sent_7d, delivered_rate, open_rate, click_rate, bounce_rate, conversions_7d}]` (from `lifecycle_sends` ⋈ `email_events`; proxy opens excluded)
- `PUT /api/admin/email/flows/{flow_key}` body `{"enabled": bool}` → writes `runtime_config` key `email.automation.<flow_key>` (audited by PLAN-5 `admin_audit_log`)
- `GET /api/admin/email/templates/{flow_key}/preview?fixture=default` → `{subject, preheader, html, text}`
- `POST /api/admin/email/templates/{flow_key}/test-send` body `{"to": "...", "sandbox": true}` → `{status, message_id}` (recipient must be an admin's own email or in `EMAIL_TEST_ALLOWLIST`)
- `GET /api/admin/email/events?email=&event=&flow_key=&cursor=` → paginated `email_events`
- `GET /api/admin/email/suppressions?cursor=` ; `DELETE /api/admin/email/suppressions/{email}` body `{"reason": "..."}` (sets `lifted_at`, never deletes)
- `POST /api/admin/email/broadcasts` body `{"segment": "works_contractors_ready", "flow_key": "newsletter_issue", "subject": "...", "scheduled_for": "..."}` → server restricts audience to `product_updates OR newsletter` and creates a Brevo campaign via `POST /v3/emailCampaigns` (sender `news.bidbharo.com`), returns `{campaign_id, audience_count}`; requires step-up (PLAN-5) before send.

- [ ] **Step 1: Failing tests**

```python
async def test_flow_toggle_requires_admin(client, user_token): assert (await client.put("/api/admin/email/flows/winback_d14", json={"enabled": False}, headers=user_token)).status_code == 403
async def test_test_send_rejects_non_allowlisted_recipient(client, admin_token): ...   # 422
async def test_suppression_lift_keeps_row_with_lifted_at(client, admin_token, db): ...
async def test_broadcast_audience_excludes_unconsented(client, admin_token, db): ...
```

- [ ] **Step 2–4:** FAIL → implement → PASS.
- [ ] **Step 5:** Commit `feat(admin): email console API`.

### Task B11: Retire legacy email paths and verify end to end

**Files:**
- Modify: `backend/app/services/email_service.py` — keep only `save_otp` / `verify_otp` / `send_otp_email` (now via `BrevoClient` + `render_email("otp")`); delete dead templates 6, 8, 9, 10 and the dark shell; `send_tender_digest`, `send_reminders_digest`, `send_welcome_email`, `send_low_credit_warning`, `send_credit_expiry_email`, `send_payment_success_invoice` become thin wrappers calling `queue_flow` or are removed with their callers updated.
- Modify: `backend/tests/test_brevo_optin.py` (update to consent service)
- Create: `backend/tests/email/test_e2e_lifecycle.py`

- [ ] **Step 1:** Failing e2e test:

```python
async def test_signup_to_receipt_journey_sends_expected_flows(client, respx_brevo, run_jobs):
    await signup_and_verify(client, "c@b.in"); await run_jobs()
    await client.post(f"/api/tenders/{T}/eligibility-check-without-credits")   # 402 path
    await run_jobs(now=now()+timedelta(hours=4))
    await capture_payment_via_webhook(client, order_for("c@b.in")); await run_jobs()
    assert sent_flow_keys(respx_brevo) == ["welcome_d0", "paywall_abandon", "topup_receipt"]
```

(The 402 call above uses the real eligibility endpoint `POST /api/compliance/{id}/check` with zero balance; the name in the test is a helper.)

- [ ] **Step 2–4:** FAIL → refactor → PASS; then run full gate: `backend/.venv/bin/pytest backend/tests/ -q`, `npm test`, `npm run lint`, `npm run build`.
- [ ] **Step 5:** `grep -rn "localhost:5173\|BidKaro\|noreply@bidkaro" backend/app src` → no output.
- [ ] **Step 6:** Commit `refactor(email): route all sends through lifecycle dispatcher`.

### Task B12: Launch checklist (ops, owner: founder + engineer)

- [ ] DMARC moved to `p=quarantine; pct=25` after 14 clean days of `p=none` reports; `p=reject` after another 14 (04 §3 rows 7–8).
- [ ] Brevo plan upgraded to Starter before enabling any `mkt` flow.
- [ ] Runtime flags: enable `email.automation.welcome_d0`, `digest_daily`, all `alert_*`, `topup_receipt` first; enable `setup_d2`, `setup_d5`, `free_read_nudge`, `paywall_abandon`, `low_credits` after 7 days with bounce <2% and complaints <0.1%; `winback_d14` and `result_prompt` last.
- [ ] Google Postmaster Tools verified for `bidbharo.com`.
- [ ] Privacy page notice version bumped to `privacy-2026-12-15` and lists purposes `service_alerts`, `product_updates`, `newsletter`.
- [ ] Holdout lift reviewed after 30 days per flow (04 §10.8 targets).

---

## Self-review notes

- Spec coverage: 04 §3 → A10/B12; §4 → B1; §5 → B2; §6 → B9; §7 → B4; §8 → A4, A6, B5; §9 → B6; §10 → B7, B8, B3; §11 → B3; §12 → B2 (sandbox/allowlist/Mailpit), B4 replay script; §13 notifications rows → B7/B8 (bell SSE belongs to PLAN-3).
- Names used across tasks: `queue_flow`, `can_send`, `set_consent`, `render_email`, `BrevoClient.send`, `make_token`/`read_token`, `FLOW_RULES`, `lifecycle_sends` statuses `queued|sent|skipped_suppressed|skipped_consent|skipped_cap|skipped_quiet|skipped_flag|skipped_holdout|cancelled|failed` (B6/B7 add `skipped_flag`, `skipped_holdout`, `cancelled` to the 04 §4.5 list; the column is free text).
