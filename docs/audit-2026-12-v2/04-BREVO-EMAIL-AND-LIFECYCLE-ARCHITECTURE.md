# 04 — Brevo Email & Lifecycle Architecture

**Date:** 2026-12-15 · **Branch:** `ui-ux-rework` (working tree incl. uncommitted) · **Scope:** every email, notification and CRM touchpoint in `backend/app/` and `src/`, plus the target Brevo transactional + marketing-automation system.
**Implementation plan:** [plans/PLAN-4-BREVO-MARKETING-AND-LIFECYCLE.md](plans/PLAN-4-BREVO-MARKETING-AND-LIFECYCLE.md) · **Sprints:** S0 (hotfixes) and S5 (lifecycle system) in [MASTER-EXECUTION-ROADMAP.md](plans/MASTER-EXECUTION-ROADMAP.md) · **Migration:** `0014_email_lifecycle`.

Paths are relative to the repo root unless they start with `be/` (= `backend/app/`).

---

## 0. Verdict

Email is BidBharo's second product surface: the morning digest, the corrigendum alert and the "closes in 48 h" reminder are what bring a contractor back every day. Today that surface is **broken in production and unsafe when it works**:

- Production sends are blocked by Brevo IP allow-listing (`docs/ROADMAP_STATUS.md:23`). OTP sign-in and password reset return HTTP 500.
- Most new users never receive the saved-search digest they were promised, because one unticked marketing checkbox also switches off service alerts.
- Mail goes out as `noreply@bidkaro.com` (old brand) with seven `http://localhost:5173` links, no unsubscribe, no plain-text part, no bounce handling.
- A public, unauthenticated, un-rate-limited newsletter endpoint lets anyone send HTML of their choosing from our domain.
- Lifecycle marketing is effectively zero: 4 of 13 templates are dead code; low-credit and expiry emails exist only as endpoints nobody calls.

| Area | Score /10 | One line |
|---|---|---|
| Transactional reliability | **3** | One synchronous Brevo attempt, no retry/queue, prod blocked, empty key = silent "success", no invoice on webhook-first payments |
| Lifecycle / marketing automation | **2** | Only digest + reminders scheduled; digest off by default; no drip, nudge, paywall, win-back, corrigendum flows; 6 attributes synced |
| Deliverability setup | **2** | Old-brand sender, no List-Unsubscribe, no unsubscribe link, no text part, no tags, no webhook, no suppression, abuse vectors |
| Security of email paths | **2** | Unescaped HTML in templates 2–11, OTP in subject stored in DB, login/reset share OTP key, public subscribe relay, anyone-can-unsubscribe-anyone |
| Consent / DPDP compliance | **2** | Opt-in server defaults, bundled consent, no consent ledger, no one-click withdrawal |
| Notifications UX (in-app) | **5** | Accessible bell, deduped reminders, preference toggles; but only reminders create notifications, shared read state, 5-min polling |
| **Email & lifecycle overall** | **2.5** | Rebuild on the job queue with a real Brevo client, webhook loop and consent ledger (PLAN-4) |

---

## 1. Current-state audit

### 1.1 Shared mechanics

- **Provider:** Brevo REST `POST https://api.brevo.com/v3/smtp/email` (`be/services/email_service.py:45`), header `api-key`, JSON body with only `sender`, `to`, `subject`, `htmlContent` (`:176-190`). No SMTP, no `textContent`, `replyTo`, `headers`, `tags`, `params` or Brevo `templateId`.
- **Sender:** `brevo_sender_email="noreply@bidkaro.com"`, `brevo_sender_name="BidKaro Procurement AI"` (`be/core/config.py:156-157`). Neither is overridden in `render.yaml`. Product, links and policy are BidBharo / `bidbharo.com` (`config.py:59`).
- **Transport:** a new `httpx.AsyncClient` per send, timeout 10 s (`email_service.py:193`), **one attempt**. 429 and 5xx are treated like 4xx (`:213-236`).
- **Logging:** every send writes `email_logs` (`email_service.py:238-264`; model `be/models/models.py:572-593`). Status never progresses past `sent` / `failed` / `dev_fallback` — no webhook updates it.
- **Empty API key = success.** `_send_brevo_email` logs, writes `status='dev_fallback'` and returns `{"success": True}` (`email_service.py:155-174`). There is no startup guard; the settings validator checks only `APP_SECRET_KEY` (`config.py:181-185`). A production deploy with a missing key tells users "code dispatched" and marks digest matches as seen while sending nothing.
- **Shell:** dark "Obsidian" HTML shell with CSS in `<head>` (`email_service.py:267-352`), brand text "BidKaro" (`:342`), footer "Automated transactional message … support@bidkaro.com" (`:346-347`) on every email, including promotional ones.
- **Sync in request:** sends are awaited inside the HTTP request. Signup does welcome + contact sync serially (up to 20 s stall); every login waits up to 10 s for the login alert.

### 1.2 Email inventory (13 templates)

| # | `template_type` | Function | Trigger | Status | Defects |
|---|---|---|---|---|---|
| 1 | `otp` | `send_otp_email` `email_service.py:355-387` | `POST /api/auth/otp/send` `be/api/auth.py:470-496`; `POST /api/auth/forgot-password` `auth.py:777-812` | live | **OTP in subject** `BidKaro Verification Passcode: {otp}` (`:379`) → stored in `email_logs.subject`, shown by `GET /api/admin/email-logs` (`be/api/admin.py:751-769`). Same Redis key `otp:{email}` for login and reset → a login code resets a password. Compared with `==` (`:103,131`). Store falls back to in-process dict because `REDIS_URL` is unset in `render.yaml` (`config.py:40`, `email_service.py:62-83`) |
| 2 | `welcome` | `send_welcome_email` `:390-420` | password register `auth.py:211-219`, Google `auth.py:428-436`, OTP `auth.py:571-578` | live | `company_name` unescaped; sent to unverified address on password signup → attacker HTML from our domain |
| 3 | `login_alert` | `send_new_login_alert` `:532-584` | every password / OTP login `auth.py:326-338, 606-618` | live | Every login, not new device; UTC time (`:543`); UA + IP unescaped |
| 4 | `low_credits` | `send_low_credit_warning` `:423-455` | only `POST /api/plans/check-low-balance` `be/api/plans.py:396-424` | **never called by UI** (`src/services/api.js:382-383`) | Threshold 10 does not fit stage prices 15/25/60; "Urgent:" subject; localhost link `:443`; spam vector (`?threshold=999999`) |
| 5 | `credit_expiry` | `send_credit_expiry_email` `:458-490` | only `POST /api/plans/trigger-expiry-check` `plans.py:340-393` | **never called** | Sums grants, ignores spend; nothing actually expires credits |
| 6 | `tender_ready` | `send_tender_ready_alert` `:493-529` | — | **dead** | `display:flex`, localhost link |
| 7 | `payment_invoice` | `send_payment_success_invoice` `:587-662` | `POST /api/plans/razorpay/verify` `plans.py:810-828` | live (one path) | **Not sent on webhook-first capture** (`plans.py:933-1054`; verify returns early on `paid`, `:674`). Always CGST+SGST, placeholder seller GSTIN — not a compliant GST invoice |
| 8 | `corrigendum_alert` | `send_corrigendum_alert` `:665-706` | — | **dead** | The highest-value alert in the product is never sent |
| 9 | `prebid_queries` | `send_prebid_queries_alert` `:709-748` | — | **dead** | — |
| 10 | `bid_package_ready` | `send_bid_package_ready_alert` `:751-791` | — | **dead** | Claims documents are "certified" |
| 11 | `opt_in_confirmation` | `send_opt_in_confirmation_email` `:922-962` | public `POST /api/newsletter/subscribe` `be/api/newsletter.py:49-118` | live | No auth, no rate limit (middleware covers auth paths only, `be/main.py:162-169`), no double opt-in, `name`/`company` unescaped (`:929-935`) → **spam/phishing relay**. Promises an unsubscribe "link below" that doesn't exist (`:947`). CTA uses `frontend_url` = localhost (`config.py:159`) |
| 12 | `tender_digest` | `send_tender_digest` `:965-1002` | job `daily_digest` → `run_daily_digest` `be/services/alerts.py:172-236` | live | Escaped (good). **Only users with `tender_alerts_opt_in`** (`alerts.py:187-188`) — see 1.3. ≤10 items/search (`alerts.py:29`). Footer points to Find page, no link |
| 13 | `reminders` | `send_reminders_digest` `:1005-1027` | job `daily_reminders` → `run_daily_reminders` `be/services/reminders.py:98-133` | live | Escaped (good). Ignores every preference (`reminders.py:115-118`); at-most-once delivery |

**Seven templates link to `http://localhost:5173`** (`email_service.py:443,478,517,650,694,736,779`).

**Missing entirely:** password-changed confirmation, payment-failed, credit-refund (failed stage), ingestion-failed, account-deletion, team invite, onboarding drip, free-read nudge, paywall abandon, inactivity/win-back, result-logging prompt, closing-in-48 h, receipt on the webhook path.

### 1.3 The digest is silently off for most users

- Sign-up shows one consent checkbox, unticked by default (`src/screens/public/SignIn.jsx:44, 297-302`).
- That box sets `marketing_opt_in`, `tender_alerts_opt_in` **and** `newsletter_opt_in` together (`be/api/auth.py:178-180, 412-414, 555-557`).
- The digest selects only `User.tender_alerts_opt_in == True` (`be/services/alerts.py:187-188`).
- The Saved-search dialog still says "Email me new matches every morning" with the toggle **on** (`src/screens/find/SavedSearches.jsx:43, 66-67`).
- Result: a user who saves a search and leaves marketing unticked gets nothing and is never told. This is a service notification the user explicitly asked for; it must not depend on marketing consent.
- Conversely the **server** defaults are opt-in: `marketing_opt_in: bool = True` in `RegisterRequest`, `GoogleAuthRequest`, `OtpVerifyRequest` (`auth.py:57,68,86`) and `server_default="true"` on all three columns (`models.py:97-99`). Any client that omits the field is opted in to marketing, contradicting the privacy policy (`src/screens/public/Legal.jsx:46`) and DPDP s.6.

### 1.4 Scheduler

- `JobWorker` maintenance loop every 60 s → `recover_stale_jobs()` + `scheduler.tick()` (`be/services/jobs.py:320-331`).
- `tick()` enqueues `digest:YYYY-MM-DD` / `reminders:YYYY-MM-DD` after 07:30 / 08:00 IST with `ON CONFLICT DO NOTHING` on `uq_jobs_kind_dedupe` (`be/services/scheduler.py:49-78`). Multi-instance safe. Good.
- **Render free plan sleeps** (`render.yaml:7`): "07:30" means "first wake after 07:30"; a quiet day gets no run. Whole missed days are never backfilled.
- **Reminders fire on exact days** (`left in (30,7,0)`, `reminders.py:52,69`; `(3,1)`, `:90`): a missed day loses the reminder permanently.
- **Reminders are at-most-once:** notifications are committed before email (`reminders.py:104-110`); a Brevo failure loses the email; a retry finds nothing new.
- **Latent crash:** `Notification.title` is `String(255)` (`models.py:844`) but a document title embeds `filename` up to 512 chars (`models.py:665`, `reminders.py:51-54`). One long filename aborts the reminders run **for every tenant**, every day.
- Digest cost: one ITR search per saved search per day at ₹0.50 (`be/services/tender_feed.py:5`), cap 10 searches per tenant (`be/api/alerts.py:26`), no global cap.

### 1.5 Corrigendum / closing / EMD-BG / refund logic

| Event | What exists | Gap |
|---|---|---|
| Corrigendum | LLM detector on uploaded corrigendum docs (`be/services/ingestion.py:1177-1194` → `be/services/corrigendum_detector.py:52`); rows in `corrigendum_changes` | No polling of ITR `last_changed` for imported tenders (`be/api/discovery.py:279, 298`); no notification; email template dead; `tenders.closing_at` never updated |
| Closing soon | In-app + reminders email at IST day 3 and day 1 (`reminders.py:30, 84-94`) | No hour-based 48 h window, no "closes today", only workspace tenders |
| EMD/BG expiry | Day 30/7/0 exact match (`reminders.py:63-74`) | Missed days lost |
| Refund due | Lost/dropped → EMD-kind instruments `refund_due` (`be/api/tenders.py:362-364`, `be/api/instruments.py:186-194`); one follow-up after 30 days (`reminders.py:75-82`) | No PBG release, no won-tender EMD release, BG/BSD kinds ignored |

### 1.6 Deliverability

- From-domain `bidkaro.com` vs product `bidbharo.com` — a phishing signal; nothing in the repo shows SPF/DKIM/DMARC for either domain.
- No `replyTo` (replies to `noreply@` vanish), no `List-Unsubscribe` / `List-Unsubscribe-Post` (Gmail/Yahoo bulk-sender requirement since 2024), no body unsubscribe link, no plain-text alternative, no preheader, dark background with `<head>` CSS that many clients strip.
- No Brevo webhook route exists (the only webhook is Razorpay, `plans.py:933`), so no bounce/complaint/suppression loop. Sends never check whether an address hard-bounced.
- Preference sync is inconsistent: turning marketing off blacklists the whole contact in Brevo (`newsletter.py:211-212`, `email_service.py:900-907`) while public unsubscribe leaves `tender_alerts_opt_in` true (`newsletter.py:144-147`), and lookups are case-sensitive (`:142`).
- **Anyone can unsubscribe anyone**: `/api/newsletter/unsubscribe` takes only an email (`newsletter.py:121-161`).

### 1.7 CRM sync today

`sync_brevo_contact` (`email_service.py:794-883`) pushes only `FIRSTNAME`, `COMPANY`, `MARKETING_OPT_IN`, `TENDER_ALERTS`, `NEWSLETTER`, `OPT_IN_DATE`, only at signup (when opted in), newsletter subscribe and preference change. `brevo_list_id` is unset in Render, so contacts join no list. No usage, payment, readiness or interest data reaches Brevo, so no segment can be built.

### 1.8 Consent / DPDP Act 2023

- Opt-in server defaults (1.3) and **bundled** consent (one box for marketing + newsletter + service alerts) violate s.6 (specific, affirmative, per purpose).
- No consent record (purpose, notice version, timestamp, IP, channel); `opt_in_updated_at` stays NULL at signup. s.6(10) puts the burden of proof on us.
- Withdrawal is not as easy as giving (s.6(4)): no link in any email; Settings needs login; the public endpoint is unauthenticated.
- No double opt-in for the newsletter; no erasure on withdrawal; no retention on `email_logs` (which holds live OTPs).
- Good: privacy page lists Brevo as processor and describes DPDP rights (`Legal.jsx:17, 59, 88-106`).

---

## 2. Target architecture

```
 domain events (signup, read_done, paywall_402, payment_captured, corrigendum_detected,
 instrument_expiring, tender_closed, credit_refunded, job_failed, ...)
        │  emit_lifecycle_event(kind, tenant_id, user_id, payload)  (same DB txn)
        ▼
 ┌──────────────────────────┐   jobs table (kind='email.send' | 'brevo.contact_sync' |
 │ lifecycle/dispatcher.py  │── 'lifecycle.tick')  SKIP LOCKED, retry 30/60/120 s
 │ - resolves flow_key      │
 │ - consent + suppression  │   ┌──────────────────────────────┐
 │ - frequency cap, quiet hr│──▶│ email/brevo_client.py        │── POST /v3/smtp/email
 │ - lifecycle_sends dedupe │   │ retry 429/5xx/timeout,        │   tags ["tx"|"mkt", flow_key]
 └──────────────────────────┘   │ sandbox header in body,       │   headers {List-Unsubscribe,...}
        ▲                       │ allowlist in non-prod         │
        │                       └──────────────────────────────┘
        │                                   │ messageId
 scheduler.tick (60 s) ── daily digest 07:30, reminders 08:00, lifecycle.tick hourly, contact sync 02:00
        │                                   ▼
 POST /api/webhooks/brevo ◀── Brevo (bearer + IP allowlist) ── email_events, email_suppressions,
                                                              email_logs.status update
 GET/POST /api/email-preferences?token=…  (login-free, HMAC token) ── email_preferences, consent_events
 Admin email console (PLAN-5 Phase C) reads email_events / lifecycle_sends / suppressions
```

Design rules:

1. **No send happens inside an HTTP request** except OTP and password reset (latency-critical); those also go through `BrevoClient` with retry, and fall back to "use Google sign-in" copy on failure.
2. **Every send is idempotent** by `lifecycle_sends(user_id, flow_key, dedupe_key)` unique. Retries never double-send.
3. **Every send passes three gates:** suppression (`email_suppressions`), consent (`email_preferences` for the flow's purpose), frequency cap + quiet hours (marketing only).
4. **Transactional vs marketing are separated** by sender subdomain, Brevo tag and purpose. Service alerts (digest, deadlines, corrigenda, EMD) are a third purpose: on by default, one-click off, never gated on marketing consent.

---

## 3. Domain authentication & deliverability checklist

Owner: founder (DNS) + engineer (code). Do in S0 before any lifecycle mail.

| # | Item | Exact value / action | Verify |
|---|---|---|---|
| 1 | Sending subdomains | `mail.bidbharo.com` → transactional + service alerts; `news.bidbharo.com` → marketing/lifecycle. Root `bidbharo.com` stays for Google Workspace / human mail | Brevo → Senders & IP → Domains shows both "Authenticated" |
| 2 | Senders | `BidBharo <alerts@mail.bidbharo.com>` (tx, alerts), `BidBharo <hello@news.bidbharo.com>` (mkt). `replyTo: support@bidbharo.com` on both | Test send shows correct From/Reply-To |
| 3 | SPF | TXT on each subdomain: `v=spf1 include:spf.brevo.com ~all` (merge with existing record if one exists; one SPF record per name) | `dig TXT mail.bidbharo.com` |
| 4 | DKIM | Add the two Brevo DKIM CNAME records (`brevo1._domainkey`, `brevo2._domainkey` → values shown in the Brevo domain wizard) per subdomain | Brevo shows DKIM ✓; Gmail "Show original" `DKIM: PASS` |
| 5 | Brevo code | TXT `brevo-code:<token>` from the wizard | Domain verified |
| 6 | DMARC phase 1 (week 1–2) | TXT `_dmarc.bidbharo.com`: `v=DMARC1; p=none; rua=mailto:dmarc@bidbharo.com; ruf=mailto:dmarc@bidbharo.com; fo=1; adkim=r; aspf=r; pct=100` | Aggregate reports arrive; ≥98% aligned pass |
| 7 | DMARC phase 2 (week 3–4) | `p=quarantine; pct=25` → `pct=100` | No legitimate source failing |
| 8 | DMARC phase 3 (week 6+) | `p=reject` | Reports clean for 14 days |
| 9 | Old domain | Keep `bidkaro.com` SPF/DMARC `p=reject` with no senders, so spoofed old-brand mail is rejected | — |
| 10 | Tags | Every send: `tags: ["tx"]` or `["mkt"]` plus `flow_key` (e.g. `["mkt","winback_d14"]`) | Brevo stats filter by tag |
| 11 | One-click unsubscribe | Marketing + service-alert mail: headers `List-Unsubscribe: <https://bidbharo.com/api/email-preferences/unsubscribe?token=…>, <mailto:unsubscribe@bidbharo.com?subject=unsub-{token}>` and `List-Unsubscribe-Post: List-Unsubscribe=One-Click` (RFC 8058), passed in the JSON `headers` object | Gmail shows "Unsubscribe" next to sender |
| 12 | Body link | Footer: "Manage email preferences" (token link) + "Unsubscribe from <purpose>" on every non-OTP email; postal address of the legal entity (`src/lib/site.js`) | Template test asserts presence |
| 13 | Plain text | `textContent` generated from the same template data for every send | Template test |
| 14 | Suppression | Local `email_suppressions` checked before every send; populated by webhook (hard_bounce, spam, blocked, invalid_email, unsubscribed) and by ≥3 soft bounces in 7 days | Unit test: suppressed address → no HTTP call |
| 15 | Warm-up | Weeks 1–2: tx + alerts only (≤300/day on Free plan). Lifecycle marketing only after DMARC phase 2 and on Brevo **Starter ($9/mo)**; move to **Standard ($18/mo)** only if we use Brevo-side automation (we don't; our scheduler owns flows) | Bounce <2%, spam complaint <0.1% (Gmail Postmaster) |
| 16 | Postmaster | Register `bidbharo.com` in Google Postmaster Tools | Domain reputation "High" |
| 17 | IP allow-list | Either add the production egress IP in Brevo → Security → Authorized IPs, or disable IP blocking (Render egress IPs are shared and can change; on the VPS use its static IP) | OTP test from prod succeeds |
| 18 | Dedicated IP | Not needed below ~50k/month (Enterprise only on Brevo). Shared IP pool is fine | — |

---

## 4. Data model (migration `0014_email_lifecycle`)

Also add each statement to `DEV_SCHEMA_PATCHES` (`be/core/schema_patches.py`).

```sql
-- 4.1 provider events (webhook), append-only
CREATE TABLE IF NOT EXISTS email_events (
  id            BIGSERIAL PRIMARY KEY,
  message_id    TEXT NOT NULL,                 -- Brevo "message-id" (<...@smtp-relay.mailin.fr>)
  email         CITEXT NOT NULL,
  event         TEXT NOT NULL,                 -- normalized: request|delivered|soft_bounce|hard_bounce|blocked|spam|invalid_email|deferred|click|opened|unique_opened|unsubscribed|error|proxy_open|unique_proxy_open
  reason        TEXT,
  link          TEXT,                          -- click events
  tags          TEXT[] NOT NULL DEFAULT '{}',
  flow_key      TEXT,                          -- derived from tags
  ts_event      TIMESTAMPTZ NOT NULL,          -- from ts_epoch (UTC ms)
  raw           JSONB NOT NULL,
  received_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_email_events UNIQUE (message_id, event, ts_event)
);
CREATE INDEX IF NOT EXISTS ix_email_events_email_ts ON email_events (email, ts_event DESC);
CREATE INDEX IF NOT EXISTS ix_email_events_flow_ts  ON email_events (flow_key, ts_event DESC);

-- 4.2 suppression list (send-time gate)
CREATE TABLE IF NOT EXISTS email_suppressions (
  email        CITEXT PRIMARY KEY,
  reason       TEXT NOT NULL,                  -- hard_bounce|spam|blocked|invalid_email|soft_bounce_threshold|manual|unsubscribed_all
  scope        TEXT NOT NULL DEFAULT 'all',    -- all|marketing  (spam/unsubscribed from mkt mail → 'marketing')
  source_event_id BIGINT REFERENCES email_events(id),
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  lifted_at    TIMESTAMPTZ,                    -- admin lift (audited in admin_audit_log)
  lifted_by    UUID
);

-- 4.3 consent ledger (DPDP s.6(10) proof), append-only
CREATE TABLE IF NOT EXISTS consent_events (
  id            BIGSERIAL PRIMARY KEY,
  user_id       UUID REFERENCES users(id) ON DELETE SET NULL,
  email         CITEXT NOT NULL,
  purpose       TEXT NOT NULL,                 -- service_alerts|product_updates|newsletter
  action        TEXT NOT NULL,                 -- granted|withdrawn|double_opt_in_confirmed
  channel       TEXT NOT NULL,                 -- signup_form|settings|preference_center|one_click|newsletter_form|admin|brevo_webhook
  notice_version TEXT NOT NULL,                -- e.g. 'privacy-2026-12-15'
  ip            INET,
  user_agent    TEXT,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_consent_events_email ON consent_events (email, created_at DESC);

-- 4.4 current preferences (materialized from consent_events + per-flow switches)
CREATE TABLE IF NOT EXISTS email_preferences (
  user_id          UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
  service_alerts   BOOLEAN NOT NULL DEFAULT true,   -- digest, deadlines, corrigenda, EMD/BG, refunds
  product_updates  BOOLEAN NOT NULL DEFAULT false,  -- lifecycle marketing (drip, nudges, win-back)
  newsletter       BOOLEAN NOT NULL DEFAULT false,
  digest_hour_ist  SMALLINT NOT NULL DEFAULT 7 CHECK (digest_hour_ist BETWEEN 5 AND 11),
  muted_flows      TEXT[] NOT NULL DEFAULT '{}',    -- per-flow opt-out, e.g. {'low_credits'}
  token_salt       TEXT NOT NULL DEFAULT encode(gen_random_bytes(8),'hex'), -- rotate to invalidate links
  updated_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 4.5 idempotent send record (one row per intended send)
CREATE TABLE IF NOT EXISTS lifecycle_sends (
  id           BIGSERIAL PRIMARY KEY,
  user_id      UUID REFERENCES users(id) ON DELETE CASCADE,
  tenant_id    UUID,
  email        CITEXT NOT NULL,
  flow_key     TEXT NOT NULL,
  dedupe_key   TEXT NOT NULL,                  -- e.g. 'welcome_d0', 'alert_corrigendum:{tender}:{corr_doc}', 'digest_daily:2026-12-16'
  status       TEXT NOT NULL DEFAULT 'queued', -- queued|sent|skipped_suppressed|skipped_consent|skipped_cap|skipped_quiet|failed
  skip_reason  TEXT,
  brevo_message_id TEXT,
  job_id       UUID,
  scheduled_for TIMESTAMPTZ NOT NULL DEFAULT now(),
  sent_at      TIMESTAMPTZ,
  created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
  CONSTRAINT uq_lifecycle_sends UNIQUE (user_id, flow_key, dedupe_key)
);
CREATE INDEX IF NOT EXISTS ix_lifecycle_sends_flow_status ON lifecycle_sends (flow_key, status, created_at DESC);

-- 4.6 user activity + Brevo identity
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_login_at    TIMESTAMPTZ;
ALTER TABLE users ADD COLUMN IF NOT EXISTS last_active_at   TIMESTAMPTZ;   -- bumped at most once per 15 min by auth dependency
ALTER TABLE users ADD COLUMN IF NOT EXISTS brevo_contact_id BIGINT;
ALTER TABLE users ADD COLUMN IF NOT EXISTS brevo_synced_at  TIMESTAMPTZ;

-- 4.7 fix consent defaults (DPDP)
ALTER TABLE users ALTER COLUMN marketing_opt_in  SET DEFAULT false;
ALTER TABLE users ALTER COLUMN newsletter_opt_in SET DEFAULT false;
ALTER TABLE users ALTER COLUMN tender_alerts_opt_in SET DEFAULT true;   -- service purpose
```

Backfill in the same migration: one `email_preferences` row per non-anonymous user (`service_alerts=true`, `product_updates=marketing_opt_in`, `newsletter=newsletter_opt_in`) and one `consent_events` row per user with `channel='migration_backfill'`, `notice_version='pre-2026-12-15'`. `email_logs.subject` rows of `template_type='otp'` are rewritten to `'Your BidBharo sign-in code'` (removes stored codes). `CITEXT` requires `CREATE EXTENSION IF NOT EXISTS citext` (first statement).

`email_logs` retention: nightly job deletes rows older than 180 days; `email_events` older than 400 days.

---

## 5. Brevo client and sending pipeline

`be/services/email/brevo_client.py` — the only module that talks to Brevo.

```python
class BrevoClient:
    async def send(self, msg: OutboundEmail) -> SendResult            # POST /v3/smtp/email
    async def upsert_contacts(self, batch: list[ContactPayload]) -> ImportResult   # POST /v3/contacts/import (batch)
    async def upsert_contact(self, c: ContactPayload) -> int | None   # POST /v3/contacts updateEnabled=true
    async def delete_contact(self, email: str) -> None                 # DPDP erasure
```

- `OutboundEmail` = `to`, `sender_kind` (`tx`|`mkt`), `subject`, `html`, `text`, `tags`, `headers`, `reply_to`, `flow_key`, `idempotency_key`.
- Payload always includes `textContent`, `replyTo`, `tags`, and `headers` (List-Unsubscribe pair for non-OTP mail; `X-Mailin-custom: flow_key=…;send_id=…` for correlation).
- **Sandbox:** when runtime flag `email.sandbox` is true, or `APP_ENV != production`, the client puts `"X-Sib-Sandbox": "drop"` **inside the JSON body's `headers` object** (not as an HTTP header). Brevo returns success, sends nothing, logs nothing. Our `email_logs` row gets `status='sandbox'`.
- **Non-prod recipient allowlist:** outside production, recipients not matching `EMAIL_TEST_ALLOWLIST` (comma list of addresses/`@domain`) are rewritten to sandbox.
- **Dev:** `EMAIL_TRANSPORT=smtp` sends to Mailpit (`localhost:1025`, UI `:8025`) so templates can be eyeballed; `EMAIL_TRANSPORT=brevo` is the default.
- **Retry:** 429 → honour `Retry-After` (cap 60 s); 5xx / timeout / connection error → retry; 400/401/403 → permanent fail (no retry). Retries happen through the jobs queue (`kind='email.send'`, `max_attempts=4`, backoff 30/60/120 s), not inline loops. OTP/reset do up to 2 inline retries (≤6 s) because the user is waiting.
- **Startup guard:** in production, empty `BREVO_API_KEY` raises at settings validation. `dev_fallback` is never `success=True` outside `APP_ENV=development`.
- **One `httpx.AsyncClient`** per process (connection pooling), timeout 10 s connect / 15 s read.

Rate limits [V]: `POST /v3/smtp/email` 3.6M requests/hour (1,000 RPS) on all plans — not a constraint. All other `/v3/smtp/*` routes 300 requests/hour; contacts routes are batched (§6.3).

---

## 6. Contact & CRM attribute sync

### 6.1 Attributes (create once via `POST /v3/contacts/attributes/normal/{NAME}`)

| Brevo attribute | Type | Source (table.column / derivation) | Updated on |
|---|---|---|---|
| `FIRSTNAME` | text | `users.display_name` (first token) | signup, profile edit |
| `COMPANY` | text | `tenants.name` | signup, company edit |
| `COMPANY_CATEGORY` | category: `works`,`goods`,`services`,`consultant`,`mixed`,`unknown` | `company_profiles.business_type` (0013) else `company_facts.fact_key='business_type'` | company save |
| `MSE_CATEGORY` | category: `micro`,`small`,`medium`,`none`,`unknown` | `company_profiles.msme_category` (0013) | company save |
| `STARTUP_DPIIT` | boolean | `company_profiles.startup_dpiit` | company save |
| `PREFERRED_STATES` | multiple-choice (36 states/UTs + `CENTRAL`) | `company_profiles.states_of_interest` (0013) ∪ `saved_searches.filters->>'state'` | company save, saved-search save |
| `PROFILE_READINESS_PCT` | float 0–100 | `profile_readiness(tenant_id)` (PLAN-2: 3-year turnover, ≥1 completed work with certificate, MSE/Udyam, GSTIN/PAN, enlistment) | company save, doc read done |
| `CREDITS_BALANCE` | float | `tenants.credit_balance` | every ledger write (debounced 10 min) |
| `TENDERS_READ_COUNT` | float | `COUNT(*)` ledger `operation_type IN ('stage1_screening','daily_free_screening')` − refunds | read done / refund |
| `ELIGIBILITY_RUNS` | float | ledger `stage2_eligibility` count | eligibility done |
| `BID_FILES` | float | ledger `stage3_compile` count | bid file done |
| `HAS_PAID` | boolean | `EXISTS payment_orders WHERE status='paid' AND mode='razorpay'` | payment captured |
| `PLAN` | category: `free`,`single`,`bidder`,`active`,`consultant` | last paid `payment_orders.plan_id` mapped to pricing v2 | payment captured |
| `LAST_PAID_AT` | date | `MAX(payment_orders.paid_at)` | payment captured |
| `TOTAL_SPEND_INR` | float | `SUM(payment_orders.amount_inr)` paid | payment captured |
| `SIGNUP_METHOD` | category: `google`,`otp`,`password` | `users.google_id` / `password_hash` / neither | signup |
| `SIGNUP_DATE` | date | `users.created_at` | signup |
| `LAST_LOGIN_AT` | date | `users.last_login_at` (0014) | login |
| `LAST_ACTIVE_AT` | date | `users.last_active_at` (0014) | nightly |
| `ACTIVE_TENDERS` | float | `tenders` with `bid_stage IN ('new','reviewing','preparing')` | nightly |
| `NEXT_DEADLINE` | date | `MIN(tenders.closing_at)` future, active | nightly |
| `SAVED_SEARCHES` | float | `COUNT(saved_searches)` | saved-search change |
| `LIFECYCLE_STAGE` | category (below) | computed | nightly + on event |
| `SERVICE_ALERTS` / `PRODUCT_UPDATES` / `NEWSLETTER` | boolean | `email_preferences.*` | preference change |
| `CONSENT_UPDATED_AT` | date | latest `consent_events.created_at` | preference change |

`LIFECYCLE_STAGE` values (first match wins):
`dormant` (no login 30 d) → `churn_risk` (paid, no activity 14 d) → `power` (≥3 bid files in 30 d) → `paying` (`HAS_PAID`) → `activated` (≥1 eligibility run) → `reader` (≥1 read) → `setup` (signed up, readiness <60%) → `new`.

**Never synced:** GSTIN, PAN, turnover figures, document contents, tender titles. Brevo gets segmentation signals, not business secrets.

### 6.2 Lists and segments

- Lists (create via `POST /v3/contacts/lists` with `folderId`): `BB · All users` (every verified user with any consent), `BB · Newsletter` (double-opt-in confirmed), `BB · Leads` (newsletter subscribers without account).
- Brevo segments (for founder broadcasts from the Admin console, PLAN-5 Phase C): `works_contractors_ready` (`COMPANY_CATEGORY=works AND PROFILE_READINESS_PCT>=60`), `paid_inactive_14d`, `never_read`, `low_credits_active` (`CREDITS_BALANCE<25 AND ACTIVE_TENDERS>0`), per-state (`PREFERRED_STATES contains X`), `consultants`.
- Broadcasts always restrict to `PRODUCT_UPDATES=true` or `NEWSLETTER=true` (enforced server-side before creating the Brevo campaign).

### 6.3 Sync worker

- **Event-driven:** domain code calls `enqueue_contact_sync(user_id, reason)` → job `kind='brevo.contact_sync'`, `dedupe_key=f"{user_id}:{10-min bucket}"` (collapses bursts).
- **Nightly 02:00 IST:** `kind='brevo.contact_sync_all'` computes attributes for users with `updated_since > brevo_synced_at` and pushes via `POST /v3/contacts/import` with `jsonBody` batches of ≤1,000 contacts (one request per batch → well under the 300 RPH limit for non-send routes even at 100k users).
- Only users with at least one consent (`service_alerts` OR `product_updates` OR `newsletter`) are synced; withdrawn-all users are **deleted** from Brevo (`DELETE /v3/contacts/{identifier}`, URL-encoded) to satisfy DPDP erasure, and kept only in our suppression list.
- Contact email in URL paths is URL-encoded (today's code does not, `email_service.py:865,894`).

---

## 7. Webhook receiver

**Endpoint:** `POST /api/webhooks/brevo` (`be/api/webhooks_brevo.py`), registered in Brevo with `type: transactional`, `events: ["sent","delivered","hardBounce","softBounce","blocked","spam","invalid","deferred","click","opened","uniqueOpened","unsubscribed"]`, `batched: true`, `auth: {"type":"bearer","token":"<BREVO_WEBHOOK_TOKEN>"}`. A second webhook of `type: marketing` for campaign unsubscribes/spam.

**Authentication (Brevo documents no HMAC signature):**
1. `Authorization: Bearer <BREVO_WEBHOOK_TOKEN>` compared with `hmac.compare_digest`; missing token in prod → endpoint returns 503 (fail closed).
2. Source IP in `1.179.112.0/20` or `172.246.240.0/20` (read from the proxy's trusted `X-Forwarded-For` hop only; configurable `BREVO_WEBHOOK_CIDRS`).
3. Body ≤ 1 MB; JSON array (batched) or object.

**Name mapping** (subscription name ≠ payload `event`):

| Subscribe as | Payload `event` | Stored `event` | Side effect |
|---|---|---|---|
| `sent` / `request` | `request` | `request` | `email_logs.status='accepted'` |
| `delivered` | `delivered` | `delivered` | `email_logs.status='delivered'` |
| `deferred` | `deferred` | `deferred` | none |
| `softBounce` | `soft_bounce` | `soft_bounce` | if ≥3 soft bounces for this email in 7 days → suppression `soft_bounce_threshold` (scope all, auto-lift after 30 days) |
| `hardBounce` | `hard_bounce` | `hard_bounce` | suppression `hard_bounce` (scope all) |
| `invalid` | `invalid_email` | `invalid_email` | suppression `invalid_email` (scope all) |
| `blocked` | `blocked` | `blocked` | suppression `blocked` (scope all) |
| `spam` | `spam` | `spam` | suppression scope `marketing`; set `product_updates=false`, `newsletter=false`; consent_event `withdrawn` channel `brevo_webhook` |
| `unsubscribed` | `unsubscribed` | `unsubscribed` | same as spam but reason `unsubscribed` |
| `opened` / `uniqueOpened` | `opened` / `unique_opened` / `proxy_open` / `unique_proxy_open` | as received | metrics only (proxy opens excluded from open rate) |
| `click` | `click` | `click` | metrics; bump `users.last_active_at` |
| — | `error` | `error` | metrics + Sentry breadcrumb |

**Idempotency:** `INSERT … ON CONFLICT (message_id, event, ts_event) DO NOTHING`. `ts_event` is derived from `ts_epoch` (UTC ms) — never from `date` (CET/CEST). Always return 200 after the insert attempt for valid auth (Brevo retries non-2xx); return 401 on bad token, 403 on bad IP.

**In-app use:** Settings → Email shows "Last 10 emails to you" with delivered/bounced status; the Admin console (PLAN-5) shows per-flow funnels and the suppression list with an audited "lift" action.

---

## 8. Consent model (DPDP Act 2023)

| Purpose | Default | Basis | Covers | Withdraw |
|---|---|---|---|---|
| Transactional | always | contract / legitimate use (s.7) | OTP, reset, receipts/invoices, credit refunds, job failed, security alerts | cannot (account email) |
| `service_alerts` | **on** at signup, shown as a pre-ticked, separately labelled line: "Tender alerts I set up: daily matches, closing dates, corrigenda, EMD/BG expiry" | consent tied to features the user configures | digest_daily, alert_* , result_prompt | one click in every alert email; Settings; per-flow mute |
| `product_updates` | **off**; separate unticked checkbox | consent | welcome drip d2/d5, free_read_nudge, paywall_abandon, low_credits, winback_d14 | one click |
| `newsletter` | off; double opt-in | consent | monthly newsletter, broadcasts | one click |

Rules:
- Every change writes `consent_events` with `notice_version` (the Legal page carries the same version string), IP and UA.
- API defaults: `marketing_opt_in=False` everywhere (`auth.py:57,68,86` fixed in PLAN-4 Task A6).
- Newsletter: `POST /api/newsletter/subscribe` → rate limit 3/hour/IP and 1/day/email, stores `pending`, sends a confirm link (HMAC token, 48 h). Only `GET /api/newsletter/confirm?token=` adds to the list. Name/company escaped.
- Unsubscribe and preference links carry `token = base64url(user_id|email · purpose · exp · HMAC-SHA256(APP_SECRET_KEY, … || token_salt))`; expiry 180 days; rotating `token_salt` invalidates all old links. The legacy email-only `/api/newsletter/unsubscribe` is removed.
- Erasure: withdrawing every purpose + account deletion deletes the Brevo contact and keeps only a hashed suppression entry.

---

## 9. Frequency caps, quiet hours, priorities

- **Quiet hours:** no `mkt` email between **21:00 and 08:00 IST**; scheduled sends roll forward to 09:00 IST. `tx` and urgent alerts (`alert_closing_48h` inside 24 h, `alert_corrigendum` with a date or EMD change) ignore quiet hours but never send between 23:00–06:00 IST unless the deadline is inside 12 h.
- **Caps (marketing):** max 1 `mkt` email per user per day, max 3 per rolling 7 days. Alerts: max 1 digest/day; other alerts batched — if ≥2 alerts for the same user fall in the same hour, they merge into one "N updates on your tenders" email.
- **Priority when capped:** `topup_receipt` (tx) > alerts > `paywall_abandon` > `low_credits` > drip > `free_read_nudge` > `winback_d14`.
- **Global kill switch:** runtime flag `email.automation.<flow_key>` (PLAN-5) checked at enqueue and again at send.
- **Never:** marketing to users with `HAS_PAID` and an open refund dispute; any email to suppressed addresses; OTP or secrets in subject lines.

---

## 10. Lifecycle & marketing catalog

Timings are IST. "Template blocks" use the component system in §11: `Header`, `Preheader`, `Hero`, `VerdictPill`, `TenderCard`, `FactRow`, `Checklist`, `CTA`, `SecondaryLink`, `CreditMeter`, `Footer(purpose)`.

### 10.1 Welcome + profile setup drip

| flow_key | Trigger | Audience | Timing | Goal | Subject / preheader | Blocks |
|---|---|---|---|---|---|---|
| `welcome_d0` (tx-class, no consent needed) | `user.email_verified` event | every new verified user | immediately | Get first profile numbers in; state free offer | "Your BidBharo account is ready" / "1 eligibility check + 1 free tender read every day" | Header · Hero ("Free account = 1 eligibility check + 1 free read a day") · Checklist (3-year turnover, largest completed work, MSE/Udyam, GSTIN — each deep-linking `/company/...`) · CTA "Add your first tender" (`/today?add=1`) · Footer(tx) |
| `setup_d2` | lifecycle.tick | `product_updates` AND readiness <60% AND signup 48 h ago | 10:30 | Reach readiness ≥60% | "Two numbers decide most tenders" / "Turnover and your largest work — 3 minutes" | Hero · FactRow (what's missing, from `profile_readiness`) · CTA `/company/finances` · SecondaryLink "Upload a CA certificate instead" |
| `setup_d5` | lifecycle.tick | `product_updates` AND (readiness <60% OR no read yet) AND signup 5 d ago | 10:30 | First read | "See what a CPWD tender asks of you" / "A sample eligibility sheet, with page citations" | Hero (sample verdict image) · TenderCard ×3 (matches for `PREFERRED_STATES`) · CTA "Read one free today" |

Skip rules: skip `setup_d2/d5` if readiness ≥60% and ≥1 read.

### 10.2 Free daily read nudge

| flow_key | Trigger | Audience | Timing | Goal | Subject / preheader | Blocks |
|---|---|---|---|---|---|---|
| `free_read_nudge` | lifecycle.tick daily | `product_updates` AND 0 reads ever AND signup ≥3 d AND ≥1 matching open tender | 09:15, max once / 7 d, max 3 total | First read | "Your free tender read is waiting" / "{n} open tenders in {state} match your work" | Hero · TenderCard ×3 with estimate VerdictPill ("Estimate") + "Read free" deep link `/find?irn=…&action=read` · Footer(mkt) |

### 10.3 Morning saved-search digest

| flow_key | Trigger | Audience | Timing | Goal |
|---|---|---|---|---|
| `digest_daily` | scheduler `digest:YYYY-MM-DD` | `service_alerts` AND ≥1 saved search with `email_digest` AND ≥1 new match | `email_preferences.digest_hour_ist` (default 07:30) | Daily return visit; read conversion |

- Subject: "{n} new tenders match '{search_name}'" (single search) or "{n} new tenders for you today". Preheader: top match title + closing date.
- Blocks: Header (date) · per saved search: section title + up to 5 `TenderCard`s — title, authority, state, value (`₹1.84 Cr`, tabular), EMD, closes in N days (orange when ≤7), **VerdictPill** from the free pre-qualification (`Likely eligible` green / `Check` amber / `Unlikely` red / `Not enough profile` grey, labelled "Estimate") and three 1-click links: **Read free** (if free read unused today) or **Read · 15 credits** → `/find?irn={irn}&action=read&utm_source=digest`, **Save to board** (free shortlist, PLAN-2), **Open on portal** · "+N more" link to `/find?saved={id}` · Footer(service_alerts) with per-search "Stop this search" token link.
- Data: overflow beyond the first page is now paginated (fixes `alerts.py:167`). Copy "new since your last digest" only after the first digest.
- Fixes: no longer gated on marketing consent; the first digest is labelled "Today's open tenders" not "new since".

### 10.4 Critical operational alerts (service_alerts)

| flow_key | Trigger | Timing | Subject / preheader | Blocks |
|---|---|---|---|---|
| `alert_corrigendum` | `corrigendum_detected` event (uploaded corrigendum, or ITR `last_changed` watch, PLAN-2 S3) | immediate (urgent rules §9) | "Corrigendum: closing date moved to {date} — {tender}" (field-specific: date / BOQ / eligibility / EMD) / "{k} changes, {m} affect your eligibility" | Hero (tender) · Was→Now table per field · "Affects: Eligibility row X" · CTA "Review changes" `/tenders/{id}/changes` · note "Re-check is free" |
| `alert_closing_48h` | lifecycle.tick hourly: active tender, `bid_stage IN (new,reviewing,preparing)`, `closing_at` in (24 h, 48 h]; second send in (0, 24 h] only if not `submitted` | hourly check | "Closes in {h} hours: {tender}" / "Bid file {ready/not ready} · EMD {status}" | FactRow (closing time, EMD, bid-file status, docs missing) · CTA "Open tender" · SecondaryLink "Mark submitted" |
| `alert_instrument_expiry` | daily 08:00: instrument active/refund_due with `expires_on - today <= 30/7/0` (`<=` with dedupe per threshold, catches missed days) | 08:00 | "EMD/BG of ₹{amt} for {authority} expires in {n} days" | FactRow (bank, number, expiry, tender) · CTA "Extend or mark released" `/instruments` |
| `alert_refund_due` | instrument `refund_due` age ≥30 d (and ≥60 d, ≥90 d) | 08:00 | "₹{amt} EMD refund pending for {n} days" / "Template letter to the department inside" | FactRow · Download "EMD refund request letter" (generated DOCX) · CTA "Mark refunded" |

All four also create an in-app `notifications` row (same dedupe key) so the bell and email agree.

### 10.5 Conversion & revenue

| flow_key | Trigger | Audience / gate | Timing | Subject / preheader | Blocks |
|---|---|---|---|---|---|
| `paywall_abandon` | `paywall_402` event (`insufficient_credits` or `stage_locked`) with no successful charge for that tender+stage within 3 h | `product_updates` | +3 h (respect quiet hours), once per tender, max 2 / 7 d | "Your eligibility check for {tender} is one step away" / "{k} rules found · closes in {d} days" | Hero · teaser counts (rules by category, from the paid read) · CreditMeter (balance vs 25) · CTA "Buy credits and continue" → `/billing?next=/tenders/{id}/eligibility&resume=eligibility` · SecondaryLink "Why 25 credits?" |
| `low_credits` | ledger write leaves balance < 25 (eligibility cost) AND user has ≥1 active tender | `product_updates` (muteable) | next 10:00, max once / 14 d | "{n} credits left — enough for {k} reads" | CreditMeter · next deadlines · pack picker (pricing v2 packs with ₹ per tender) · CTA `/billing` |
| `topup_receipt` (tx) | `payment_captured` from **either** verify or webhook path, dedupe on `payment_orders.order_id` | every payer | immediate | "Receipt: ₹{amt} · {credits} credits added" | Receipt table (invoice no., GSTIN, taxable value, CGST/SGST or IGST — from PLAN-5 Phase E invoice series) · **Credit guide**: "What {credits} credits buy: {n} reads, {m} eligibility checks, {k} bid files; re-runs free; failed stages refunded automatically" · CTA "Back to {last tender}" · PDF invoice attachment |

### 10.6 Post-bid & retention

| flow_key | Trigger | Audience | Timing | Subject / preheader | Blocks |
|---|---|---|---|---|---|
| `result_prompt` | `closing_at + 7 d` (and +21 d) for tenders with `bid_stage='submitted'` and no `outcome_jsonb` | `service_alerts` | 11:00 | "Did you win {tender}?" / "Log L1 and your rank — it sharpens your next bid" | Three 1-click buttons: Won / Lost / Not opened yet → `/tenders/{id}?outcome=won|lost` (opens OutcomeDialog) · Hint: lost → "EMD refund due — we'll track it" |
| `winback_d14` | no `last_active_at` for 14 d AND (≥1 read ever) | `product_updates` | 10:00 Tue/Thu, once per 60 d | "{n} tenders in {state} close this month" / "Your free read today is unused" | TenderCard ×5 (personalised by `PREFERRED_STATES` + category) with estimate pills · CTA "Read one free" · Footer(mkt) |

### 10.7 Transactional (no marketing consent; tag `tx`)

| Key | Trigger | Notes |
|---|---|---|
| `otp` | `/auth/otp/send` | Subject **"Your BidBharo sign-in code"** (never the code). Body shows code, expiry 5 min, device/IP. Namespace `otp:login:{email}`; per-recipient cooldown 30 s and 10/day; constant-time compare |
| `password_reset` | `/auth/forgot-password` | Separate namespace `otp:reset:{email}`; same response for unknown emails (remove account-existence oracle, `auth.py:790-806`) |
| `password_changed` | password set/changed | "If this wasn't you" link → force sign-out (token_version bump) |
| `topup_receipt` | §10.5 | webhook + verify path |
| `credit_refund` | `refund()` in `be/services/credits.py:194-242` | "We returned {n} credits — {reason}" (failed read/eligibility/bid file); reassures the trust promise |
| `job_failed` | final job failure for read / bid file with refund | Plain reason ("scanned PDF — upload a text copy", "AI service busy — retry free") + CTA |
| `login_alert` | login from a **new device** only (UA hash + /24 not seen in 90 d) | Escaped UA/IP, IST time |

### 10.8 Flow KPIs

| Flow | Primary KPI | Target |
|---|---|---|
| welcome_d0 → setup_d5 | readiness ≥60% within 7 d | 45% of verified signups |
| free_read_nudge | first read within 72 h of email | 20% |
| digest_daily | click-to-read conversion | ≥6% of delivered digests produce a read |
| alert_corrigendum | open within 12 h; re-check run | 70% / 40% |
| alert_closing_48h | tender moved to `submitted` before close | +15 pp vs control |
| paywall_abandon | purchase within 48 h | 12% |
| low_credits | top-up within 14 d | 18% |
| topup_receipt | resume rate (deep link clicked) | 50% |
| result_prompt | outcome logged | 40% |
| winback_d14 | 30-day reactivation | 8% |
| deliverability | hard bounce / spam complaint | <1% / <0.08% |

Measurement: `lifecycle_sends` (sent) ⋈ `email_events` (opened/click) ⋈ product events (ledger, `tenders.bid_stage`, `payment_orders`). 10% holdout per marketing flow (`hash(user_id) % 10 == 0` → `skipped_holdout`) to measure lift.

---

## 11. Template system

- **Stack:** Jinja2 templates + `premailer` CSS inlining at render time (pure Python, no Node build step on the API). Files under `be/services/email/templates/` (`base.html.j2`, `base.txt.j2`, `blocks/*.html.j2`, `flows/<flow_key>.html.j2` + `.txt.j2` + `meta.yaml` holding subject/preheader/tags/purpose).
- **Autoescape on** (`select_autoescape(["html"])`) — fixes every unescaped interpolation by construction.
- **Light, table-based, 600 px** single column, mobile-first (`@media (max-width:600px)` stacks; works in Gmail app, Outlook 2016+). No `display:flex`, no `<head>`-only CSS, web-safe font stack `'IBM Plex Sans', Arial, sans-serif`; numbers in `'IBM Plex Mono', Consolas, monospace` with right alignment.
- **Brand tokens** (mirror `src/ui/tokens.css`): ink `#13213F`, ink-2 `#4A5672`, paper `#FFFFFF`, canvas `#EEF1F6`, rule `#D9DEE8`, navy `#0E3A8A`, saffron (time/urgency only) `#C94A06`, pass `#1C7C47`, fail `#B42318`, warn `#9A5706`. Header: navy band 4 px + logo PNG (≤20 KB, hosted on `bidbharo.com/email/logo@2x.png`). CTA: navy background, white text, 44 px min height, radius 8, bulletproof VML fallback for Outlook.
- **VerdictPill:** inline-block, radius 999, 12 px bold, colour by verdict, always with a text label (never colour alone) and "Estimate" suffix for pre-qualification.
- **Preheader** hidden span on every template; **Footer(purpose)** renders legal entity, address, "Why you got this", preference link, and the purpose-specific unsubscribe link.
- **Preview:** `python -m app.services.email.preview <flow_key> --fixture <name>` writes HTML to `/tmp`; the Admin console (PLAN-5 Phase C) renders the same function. Snapshot tests per flow (`tests/email/snapshots/`).
- **Plain text** rendered from `.txt.j2` with the same context.

---

## 12. Safe local / staging testing

| Environment | Transport | Guard |
|---|---|---|
| Dev laptop | Mailpit (`EMAIL_TRANSPORT=smtp`, `SMTP_HOST=localhost`, `SMTP_PORT=1025`) | Nothing leaves the machine |
| CI / pytest | `respx` mocks for `https://api.brevo.com/v3/*` | Test fails if any un-mocked Brevo call happens (`respx.mock(assert_all_called=False, assert_all_mocked=True)`) |
| Staging | Brevo with `"headers": {"X-Sib-Sandbox": "drop"}` in body (forced when `APP_ENV != production`) | Plus `EMAIL_TEST_ALLOWLIST=@bidbharo.com,qa@…` — only allowlisted recipients get real sends when `email.sandbox=false` |
| Production | Brevo live | Runtime flag `email.sandbox` (PLAN-5) can force sandbox for incident response; every flag change audited |

Webhook testing: `scripts/brevo_webhook_replay.py fixtures/brevo/*.json --url http://localhost:8000/api/webhooks/brevo --token $BREVO_WEBHOOK_TOKEN` replays recorded payloads (one per event type).

---

## 13. In-app notifications (bell) upgrades

- Every alert flow writes the matching `notifications` row with the same `dedupe_key`.
- Per-user read state: new table not needed — add `notification_reads(user_id, notification_id)` in 0014 only if team workspaces (0016) ship; until then tenant-wide rows stay as is (documented limitation).
- Bell refresh: replace 5-min polling with the tender SSE channel (`GET /api/tenders/{id}/events` is per tender; add `GET /api/notifications/stream` in S6) — PLAN-3 owns the UI.
- Settings → Email: three purpose toggles + digest hour + per-flow mutes + "Last 10 emails" delivery log.

---

## 14. Cost

- Brevo: Free (300/day) covers S0–S5 dev and early prod tx; **Starter $9/mo (~₹830)** from the first lifecycle launch (5,000+ emails/month, no Brevo logo). Brevo-side automation (Standard $18) is not required because flows run in our scheduler.
- ITR digest searches: ₹0.50 each; global cap `alerts.digest_max_searches_per_day` (default 2,000 ⇒ ≤ ₹1,000/day) in runtime_config.

---

## 15. Risks

| Risk | Mitigation |
|---|---|
| Brevo account suspension from abuse (public subscribe, OTP spray) | Rate limits + double opt-in + per-recipient OTP cap before any marketing volume |
| Webhook spoofing (no HMAC) | Bearer token + CIDR allowlist + idempotent inserts; suppression only ever reduces sending |
| DMARC `p=reject` breaks an unknown sender (e.g. Google Workspace on root) | Stage via `p=none` reports for 14 days; marketing on its own subdomain |
| Over-mailing contractors who already use WhatsApp | Caps + quiet hours + holdout; WhatsApp alerts remain Phase 3 |
| Render sleep delays digests | Move to always-on instance / VPS (MASTER roadmap); hourly `lifecycle.tick` catches up same day; reminders use `<=` thresholds |
