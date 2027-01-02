"""
BidBharo — Brevo transactional email service and OTP store.

- OTPs: 6 digits, stored per purpose (`otp:{login|reset|confirm|close}:{email}`) in Redis or an in-memory fallback,
  compared in constant time; per-recipient cooldown (30 s) and daily cap (10) per purpose.
- Sends go through `_send_brevo_email`: BidBharo sender, replyTo, HTML plus a plain-text part, two short
  retries on 429/5xx, and one `email_logs` row per email. The OTP itself never appears in a subject or a log.
- No Brevo key: development logs the email (`dev_fallback`); any other environment reports `not_configured`
  (production refuses to boot without a key, see Settings).
- Every value interpolated into a template is HTML-escaped; links use `settings.public_app_url`.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import re
import secrets
import time
import uuid
from datetime import datetime, timedelta, timezone
from html import escape, unescape
from typing import Any, Literal
from urllib.parse import quote

import httpx
import redis.asyncio as aioredis
import structlog
from sqlalchemy import func, select, update

from app.core.config import get_settings
from app.core.database import db_session
from app.models import EmailLog, EmailSuppression, User
from app.services.messages import links
from app.services.messages.catalog import BY_KEY, is_essential
from app.services.messages.control import is_on
from app.services.messages.prefs import wants_email

HELD = ("switched_off", "suppressed", "opted_out")  # nothing went out, on purpose
CHOICES_MARK = "<!--choices-->"  # where the "choose what you get" links go in a message that can be stopped

logger = structlog.get_logger(__name__)

OtpPurpose = Literal["login", "reset", "confirm", "close"]
OTP_SUBJECTS: dict[str, str] = {
    "close": "Your code to delete your BidBharo account",
    "confirm": "Confirm your email for BidBharo",
    "login": "Your BidBharo sign-in code",
    "reset": "Your BidBharo password reset code",
}
OTP_COOLDOWN_SECONDS = 30
OTP_DAILY_MAX = 10
OTP_MAX_ATTEMPTS = 4
RETRY_DELAYS: tuple[float, ...] = (1.0, 3.0)  # two inline retries (≤ 6 s in all) on 429 / 5xx / network errors
IST = timezone(timedelta(hours=5, minutes=30))

# In-memory fallback when Redis is unavailable: key -> (value, expires_at epoch seconds)
_MEMORY_STORE: dict[str, tuple[str, float]] = {}


def generate_otp_code(length: int = 6) -> str:
    """Generate a cryptographically secure numeric OTP."""
    return "".join(str(secrets.randbelow(10)) for _ in range(length))


def html_to_text(html: str) -> str:
    """Plain-text twin of an HTML email: tags stripped, link URLs kept in parentheses."""
    s = re.sub(r"(?is)<(head|style|script)\b.*?</\1>", "", html or "")
    s = re.sub(r'(?is)<a\b[^>]*href="([^"]*)"[^>]*>(.*?)</a>',
               lambda m: f"{re.sub(r'<[^>]+>', '', m.group(2)).strip()} ({m.group(1)})", s)
    s = re.sub(r"(?i)<br\s*/?>", "\n", s)
    s = re.sub(r"(?i)</(p|div|li|h[1-6]|tr|ul|table)>", "\n", s)
    s = re.sub(r"(?i)<li\b[^>]*>", "- ", s)
    s = re.sub(r"<[^>]+>", "", s)
    s = unescape(s)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in s.splitlines()]
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return "\n".join(out).strip()


def _e(value: Any) -> str:
    return escape("" if value is None else str(value))


def _mem_get(key: str) -> str | None:
    hit = _MEMORY_STORE.get(key)
    if hit is None:
        return None
    if time.time() > hit[1]:
        _MEMORY_STORE.pop(key, None)
        return None
    return hit[0]


class EmailService:
    def __init__(self):
        self.settings = get_settings()
        self.brevo_api_url = "https://api.brevo.com/v3/smtp/email"
        self._redis_client: aioredis.Redis | None = None

    async def _get_redis(self) -> aioredis.Redis | None:
        if self._redis_client is None:
            try:
                self._redis_client = aioredis.from_url(
                    self.settings.redis_url, decode_responses=True, socket_connect_timeout=2.0,
                )
            except Exception as e:
                logger.warning("redis_connection_failed_using_memory", error=str(e))
                self._redis_client = None
        return self._redis_client

    # ── Small key-value store: Redis, else process memory ──

    async def _kv_get(self, key: str) -> str | None:
        r = await self._get_redis()
        if r:
            try:
                return await r.get(key)
            except Exception as e:
                logger.warning("redis_get_failed_using_memory", error=str(e))
        return _mem_get(key)

    async def _kv_set(self, key: str, value: str, ttl: int, nx: bool = False) -> bool:
        r = await self._get_redis()
        if r:
            try:
                return bool(await r.set(key, value, ex=max(1, int(ttl)), nx=nx))
            except Exception as e:
                logger.warning("redis_set_failed_using_memory", error=str(e))
        if nx and _mem_get(key) is not None:
            return False
        _MEMORY_STORE[key] = (value, time.time() + ttl)
        return True

    async def _kv_ttl(self, key: str) -> int:
        r = await self._get_redis()
        if r:
            try:
                return int(await r.ttl(key))
            except Exception:
                pass
        hit = _MEMORY_STORE.get(key)
        return max(0, int(hit[1] - time.time())) if hit else 0

    async def _kv_del(self, key: str) -> bool:
        """True for the one caller that removed it."""
        gone = False
        r = await self._get_redis()
        if r:
            try:
                gone = bool(await r.delete(key))
            except Exception:
                pass
        return _MEMORY_STORE.pop(key, None) is not None or gone

    async def _kv_incr(self, key: str, ttl: int) -> int:
        r = await self._get_redis()
        if r:
            try:
                n = int(await r.incr(key))
                if n == 1:
                    await r.expire(key, ttl)
                return n
            except Exception as e:
                logger.warning("redis_incr_failed_using_memory", error=str(e))
        n = int(_mem_get(key) or 0) + 1
        expires = _MEMORY_STORE[key][1] if key in _MEMORY_STORE else time.time() + ttl
        _MEMORY_STORE[key] = (str(n), expires)
        return n

    # ── OTP ──

    @staticmethod
    def _otp_key(email: str, purpose: str) -> str:
        return f"otp:{purpose}:{email.strip().lower()}"

    async def save_otp(self, email: str, code: str, purpose: OtpPurpose = "login") -> None:
        """Store a code for one purpose; a login code can never reset a password and vice versa."""
        key = self._otp_key(email, purpose)
        await self._kv_del(f"{key}:tries")
        await self._kv_set(key, json.dumps({"code": code}), self.settings.otp_expire_seconds)

    async def verify_otp(self, email: str, code: str, purpose: OtpPurpose = "login") -> tuple[bool, str]:
        """Returns (success, message). Constant-time compare; 4 wrong tries invalidate the code, also when sent together."""
        key = self._otp_key(email, purpose)
        raw = await self._kv_get(key)
        if not raw:
            return False, "Verification code has expired or was not requested. Please request a new code."
        tries = await self._kv_incr(f"{key}:tries", self.settings.otp_expire_seconds)  # counted before the answer is known
        if tries <= OTP_MAX_ATTEMPTS and hmac.compare_digest(str(json.loads(raw).get("code", "")), (code or "").strip()):
            if not await self._kv_del(key):  # pressed twice: the first press has used the code
                return False, "This code has just been used. If you are not signed in, request a new code."
            return True, "Verification successful"
        if tries >= OTP_MAX_ATTEMPTS:
            if tries == OTP_MAX_ATTEMPTS:  # later ones are refused by the count, and must not take the code from a right last try
                await self._kv_del(key)
            return False, "Too many invalid attempts. This code is no longer valid. Please request a new one."
        return False, f"Incorrect verification code ({OTP_MAX_ATTEMPTS - tries} attempts remaining)."

    async def otp_cooldown_ok(self, email: str, purpose: OtpPurpose) -> tuple[bool, int]:
        """
        Reserve one send for this recipient and purpose. Returns (allowed, seconds_to_wait).
        At most one send per 30 s and 10 per IST day.
        """
        clean = email.strip().lower()
        day_key = f"otp_day:{purpose}:{clean}:{datetime.now(IST).strftime('%Y-%m-%d')}"
        if int(await self._kv_get(day_key) or 0) >= OTP_DAILY_MAX:
            return False, max(1, await self._kv_ttl(day_key))
        cd_key = f"otp_cd:{purpose}:{clean}"
        if not await self._kv_set(cd_key, "1", OTP_COOLDOWN_SECONDS, nx=True):
            return False, max(1, await self._kv_ttl(cd_key))
        await self._kv_incr(day_key, 86_400)
        return True, 0

    # ── Sender ──

    def _url(self, path: str = "") -> str:
        return self.settings.public_app_url.rstrip("/") + path

    async def _held_back(self, template_type: str, email: str) -> str | None:
        """Why this message must not go out: switched off by the admin, a bounced address, or a person who said no."""
        if is_essential(template_type):
            return None
        if not await is_on(template_type, "email"):
            return "switched_off"
        async with db_session() as db:
            if await db.get(EmailSuppression, email) is not None:
                return "suppressed"
            user = (await db.execute(select(User).where(func.lower(User.email) == email).limit(1))).scalar_one_or_none()
        stream = BY_KEY[template_type].stream
        return "opted_out" if user is not None and stream and not wants_email(user, stream) else None

    @staticmethod
    def _with_choices(template_type: str, email: str, html: str, headers: dict[str, str] | None) -> tuple[str, dict[str, str] | None]:
        """Under every message a person can stop: a link to choose what they get, one to stop this kind, and the button mail programs show."""
        message = BY_KEY.get(template_type)
        if message is None or message.stream is None:
            return html.replace(CHOICES_MARK, ""), headers
        off = links.off_url(email, message.stream)
        footer = f'<br><a href="{_e(links.manage_url(email))}" style="color:#013D8D;text-decoration:underline;">Choose what you get</a>'
        if not headers or "List-Unsubscribe" not in headers:
            footer += f' · <a href="{_e(off)}" style="color:#013D8D;text-decoration:underline;">Unsubscribe</a>'
            headers = {**(headers or {}), "List-Unsubscribe": f"<{off}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}
        return html.replace(CHOICES_MARK, footer), headers

    async def _send_brevo_email(
        self,
        to_email: str,
        subject: str,
        html_content: str,
        template_type: str,
        tenant_id: uuid.UUID | None = None,
        related_id: str | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """
        Send one email through Brevo and record it in email_logs. With related_id, the existing marker row
        (template_type, related_id) is updated instead of adding a row (see services/email/receipts.py).
        """
        clean_email = to_email.strip().lower()
        if held := await self._held_back(template_type, clean_email):
            logger.info("email_held_back", template=template_type, reason=held)
            return {"success": True, "status": held}
        html_content, extra_headers = self._with_choices(template_type, clean_email, html_content, extra_headers)
        api_key = (self.settings.brevo_api_key or "").strip()

        async def record(status: str, message_id: str | None = None, error: str | None = None) -> None:
            await self._record_email_log(recipient=clean_email, subject=subject, template_type=template_type,
                                         status=status, brevo_message_id=message_id, error_message=error,
                                         tenant_id=tenant_id, related_id=related_id)

        if not api_key:
            if self.settings.app_env == "development":
                logger.warning("brevo_email_simulated_no_api_key", email=clean_email, template=template_type,
                               subject=subject)
                await record("dev_fallback")
                return {"success": True, "status": "dev_fallback", "message": "Email logged (development)"}
            logger.error("brevo_not_configured", email=clean_email, template=template_type)
            await record("not_configured", error="BREVO_API_KEY is not set")
            return {"success": False, "status": "not_configured", "error": "BREVO_API_KEY is not set"}

        payload: dict[str, Any] = {
            "sender": {"name": self.settings.brevo_sender_name, "email": self.settings.brevo_sender_email},
            "replyTo": {"name": "BidBharo", "email": self.settings.brevo_reply_to},
            "to": [{"email": clean_email}],
            "subject": subject,
            "htmlContent": html_content,
            "textContent": html_to_text(html_content),
            "tags": [template_type],
        }
        if extra_headers:
            payload["headers"] = extra_headers
        headers = {"api-key": api_key, "Content-Type": "application/json", "Accept": "application/json"}

        err_msg = ""
        status_code: int | None = None
        for attempt, delay in enumerate((0.0, *RETRY_DELAYS)):
            if attempt and delay:
                await asyncio.sleep(delay)
            try:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    res = await client.post(self.brevo_api_url, json=payload, headers=headers)
            except httpx.RequestError as e:
                err_msg, status_code = f"Brevo unreachable: {e}", None
                continue
            status_code = res.status_code
            if status_code in (200, 201, 202):
                msg_id = (res.json() if res.content else {}).get("messageId")
                logger.info("brevo_email_delivered", email=clean_email, message_id=msg_id, template=template_type)
                await record("sent", message_id=msg_id)
                return {"success": True, "status": "sent", "messageId": msg_id}
            err_msg = f"Brevo HTTP {status_code}: {res.text[:500]}"
            if status_code in (401, 403):
                logger.error("brevo_auth_failure", status=status_code, error=err_msg, template=template_type)
                break
            if status_code != 429 and status_code < 500:
                break

        logger.error("brevo_email_rejected", error=err_msg, email=clean_email, template=template_type)
        await record("failed", error=err_msg)
        return {"success": False, "status": "failed", "error": err_msg, "http_status": status_code}

    async def _record_email_log(
        self,
        recipient: str,
        subject: str,
        template_type: str,
        status: str,
        brevo_message_id: str | None = None,
        error_message: str | None = None,
        tenant_id: uuid.UUID | None = None,
        related_id: str | None = None,
    ) -> None:
        try:
            async with db_session() as session:
                if related_id:
                    res = await session.execute(
                        update(EmailLog)
                        .where(EmailLog.template_type == template_type, EmailLog.related_id == related_id)
                        .values(status=status, brevo_message_id=brevo_message_id, error_message=error_message,
                                subject=subject[:255])
                    )
                    if res.rowcount:
                        await session.commit()
                        return
                session.add(EmailLog(
                    id=uuid.uuid4(), tenant_id=tenant_id, recipient_email=recipient, subject=subject[:255],
                    template_type=template_type, status=status, brevo_message_id=brevo_message_id,
                    error_message=error_message, related_id=related_id,
                ))
                await session.commit()
        except Exception as e:
            logger.error("failed_to_persist_email_log", error=str(e))

    # ── Layout ──

    def _base_email_shell(
        self,
        title: str,
        badge: str,
        inner_html: str,
        unsubscribe_url: str | None = None,
    ) -> str:
        """BidBharo Cobalt (#013D8D) + Orange (#EC4F01) responsive 600px table-based shell."""
        unsub_html = (
            f' · <a href="{_e(unsubscribe_url)}" style="color:#013D8D;text-decoration:underline;">Unsubscribe</a>'
            if unsubscribe_url
            else ""
        )
        return f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{_e(title)}</title></head>
<body style="margin:0;padding:0;background:#F3F6FB;font-family:-apple-system,'Segoe UI',Roboto,Arial,sans-serif;color:#111827;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F3F6FB;padding:24px 12px;">
<tr><td align="center">
<table role="presentation" width="600" cellpadding="0" cellspacing="0" style="max-width:600px;width:100%;background:#ffffff;border:1px solid #E2E8F0;border-radius:14px;overflow:hidden;">
<tr><td style="background:#013D8D;padding:20px 28px;border-bottom:4px solid #EC4F01;">
<div style="font-size:22px;font-weight:800;letter-spacing:-0.02em;color:#ffffff;">Bid<span style="color:#FF8B52;">Bharo</span></div>
<div style="font-size:11px;font-weight:700;color:#DBEAFE;text-transform:uppercase;letter-spacing:.08em;margin-top:4px;">{_e(badge)}</div>
</td></tr>
<tr><td style="padding:24px 28px;font-size:14px;line-height:1.65;color:#1F2937;">
{inner_html}
</td></tr>
<tr><td style="padding:16px 28px 22px;background:#F8FAFC;border-top:1px solid #E2E8F0;font-size:12px;color:#64748B;line-height:1.5;">
BidBharo · AI Tender Documentation &amp; Intelligence<br>
Questions? Reply to this email or write to <a href="mailto:support@bidbharo.com" style="color:#013D8D;text-decoration:none;">support@bidbharo.com</a>{unsub_html}{CHOICES_MARK}
</td></tr>
</table>
</td></tr>
</table>
</body>
</html>"""

    def _button(self, href: str, label: str, accent: bool = False) -> str:
        bg = "#EC4F01" if accent else "#013D8D"
        return (f'<p style="margin:24px 0;"><a href="{_e(href)}" style="display:inline-block;background:{bg};'
                f'color:#ffffff;font-weight:700;text-decoration:none;padding:12px 22px;border-radius:8px;">'
                f'{_e(label)}</a></p>')

    # ── 1. OTP ──

    async def send_otp_email(
        self, to_email: str, otp_code: str, tenant_id: uuid.UUID | None = None, purpose: OtpPurpose = "login",
    ) -> dict[str, Any]:
        """Store and send a 6-digit code. The code is in the body only, never in the subject or the log."""
        clean_email = to_email.strip().lower()
        await self.save_otp(clean_email, otp_code, purpose=purpose)
        expire_mins = max(1, self.settings.otp_expire_seconds // 60)
        action = {"login": "sign in to", "reset": "reset your password on", "confirm": "confirm your email on",
                  "close": "delete your account and everything in it on"}[purpose]
        inner = f"""
        <h1 style="font-size:20px;margin:0 0 12px;">{_e(OTP_SUBJECTS[purpose])}</h1>
        <p>Use this code to {action} BidBharo as <strong>{_e(clean_email)}</strong>.</p>
        <p style="font-family:Consolas,monospace;font-size:32px;font-weight:800;letter-spacing:8px;color:#1d4ed8;">{_e(otp_code)}</p>
        <p>It is valid for {expire_mins} minutes. BidBharo will never ask you for this code by phone or chat.</p>
        <p style="color:#6b7280;">If you did not ask for it, ignore this email.</p>
        """
        res = await self._send_brevo_email(
            to_email=clean_email,
            subject=OTP_SUBJECTS[purpose],
            html_content=self._base_email_shell(OTP_SUBJECTS[purpose], "Verification", inner),
            template_type="password_reset" if purpose == "reset" else "otp",
            tenant_id=tenant_id,
        )
        # Echo the code only for local development without a Brevo key; never in staging/production.
        if not self.settings.email_enabled and self.settings.app_env == "development":
            logger.warning("dev_otp", email=clean_email, purpose=purpose, code=otp_code)
            res["dev_otp"] = otp_code
        return res

    # ── 2. Welcome ──

    async def send_welcome_email(
        self, to_email: str, company_name: str, trial_credits: int = 25, tenant_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        inner = f"""
        <h1 style="font-size:20px;margin:0 0 12px;">Welcome to BidBharo{_e(", " + company_name if company_name else "")}</h1>
        <p>Your workspace is ready. Read a tender, check your eligibility against your company papers, and make the bid file.</p>
        <p><strong>{_e(trial_credits)} free credits</strong> are added once your email address is verified.</p>
        <ul>
          <li>Upload your first tender (NIT/RFP).</li>
          <li>Add your company documents so eligibility checks use your real numbers.</li>
        </ul>
        {self._button(self._url("/today"), "Open BidBharo")}
        """
        return await self._send_brevo_email(
            to_email=to_email,
            subject="Welcome to BidBharo",
            html_content=self._base_email_shell("Welcome to BidBharo", "Welcome", inner),
            template_type="welcome",
            tenant_id=tenant_id,
        )

    # ── 3. Low credits ──

    async def send_low_credit_warning(
        self, to_email: str, company_name: str, current_credits: int, threshold: int = 10,
        tenant_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        inner = f"""
        <h1 style="font-size:20px;margin:0 0 12px;">Your credits are running low</h1>
        <p>{_e(company_name or "Your company")} has <strong>{_e(current_credits)} credits</strong> left (below {_e(threshold)} credits).</p>
        <p>Reading a tender, checking eligibility and making a bid file each use credits.</p>
        {self._button(self._url("/billing"), "Add credits")}
        """
        return await self._send_brevo_email(
            to_email=to_email,
            subject=f"{current_credits} credits left on BidBharo",
            html_content=self._base_email_shell("Low credits", "Credits", inner),
            template_type="low_credits",
            tenant_id=tenant_id,
        )

    # ── 5. Tender ready ──

    async def send_tender_ready_alert(
        self, to_email: str, company_name: str, tender_title: str, readiness_score: int,
        tender_id: str | uuid.UUID, tenant_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        inner = f"""
        <h1 style="font-size:20px;margin:0 0 12px;">Your tender has been read</h1>
        <p><strong>{_e(tender_title)}</strong></p>
        <p>Readiness score: <strong>{_e(readiness_score)}%</strong></p>
        {self._button(self._url(f"/tenders/{tender_id}/overview"), "Open the tender")}
        """
        return await self._send_brevo_email(
            to_email=to_email,
            subject=f"Tender read: {tender_title[:60]}",
            html_content=self._base_email_shell("Tender read", "Tender ready", inner),
            template_type="tender_ready",
            tenant_id=tenant_id,
        )

    # ── 6. New sign-in ──

    async def send_new_login_alert(
        self, to_email: str, company_name: str = "", ip_address: str = "Unknown IP", user_agent: str = "",
        device_info: str | None = None, login_time_str: str | None = None, tenant_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        time_str = login_time_str or datetime.utcnow().strftime("%d %b %Y, %H:%M UTC")
        device = (device_info or user_agent or "Unknown browser")[:64]
        inner = f"""
        <h1 style="font-size:20px;margin:0 0 12px;">New sign-in to your account</h1>
        <p>Someone signed in to BidBharo as <strong>{_e(to_email)}</strong>.</p>
        <table role="presentation" style="font-size:13px;">
          <tr><td style="color:#6b7280;padding:4px 12px 4px 0;">Time</td><td>{_e(time_str)}</td></tr>
          <tr><td style="color:#6b7280;padding:4px 12px 4px 0;">IP address</td><td>{_e(ip_address)}</td></tr>
          <tr><td style="color:#6b7280;padding:4px 12px 4px 0;">Device</td><td>{_e(device)}</td></tr>
        </table>
        <p>If this was not you, reset your password now and reply to this email.</p>
        {self._button(self._url("/login"), "Sign in and change your password")}
        """
        return await self._send_brevo_email(
            to_email=to_email,
            subject="New sign-in to your BidBharo account",
            html_content=self._base_email_shell("New sign-in", "Security", inner),
            template_type="login_alert",
            tenant_id=tenant_id,
        )

    # ── 7. Payment receipt ──

    async def send_payment_success_invoice(
        self, to_email: str, company_name: str, plan_name: str, credits_added: int, amount_inr: float,
        payment_id: str, order_id: str, invoice_no: str, tenant_id: uuid.UUID | None = None,
        related_id: str | None = None,
    ) -> dict[str, Any]:
        rows = "".join(
            f'<tr><td style="color:#6b7280;padding:4px 12px 4px 0;">{_e(k)}</td><td style="text-align:right;">{_e(v)}</td></tr>'
            for k, v in (
                ("Invoice", invoice_no), ("Payment reference", payment_id), ("Order reference", order_id),
                ("Total paid", f"₹{amount_inr:.2f}"),
            )
        )
        inner = f"""
        <h1 style="font-size:20px;margin:0 0 12px;">Payment received</h1>
        <p>Thank you{_e(", " + company_name if company_name else "")}. <strong>{_e(credits_added)} credits</strong> ({_e(plan_name)}) are in your account.</p>
        <p>Credits valid for 12 months.</p>
        <table role="presentation" style="font-size:13px;width:100%;">{rows}</table>
        <p style="font-size:12px;color:#6b7280;margin-top:12px;">This is a payment invoice. No GST is charged.</p>
        {self._button(self._url("/billing"), "See your invoices")}
        """
        return await self._send_brevo_email(
            to_email=to_email,
            subject=f"Receipt {invoice_no}: ₹{amount_inr:.0f} for {plan_name}",
            html_content=self._base_email_shell("Payment invoice", "Invoice", inner),
            template_type="payment_invoice",
            tenant_id=tenant_id,
            related_id=related_id,
        )

    # ── 8. Corrigendum ──

    async def send_corrigendum_alert(
        self, to_email: str, company_name: str, tender_title: str, corrigendum_title: str, impact_summary: str,
        tender_id: str | uuid.UUID, tenant_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        inner = f"""
        <h1 style="font-size:20px;margin:0 0 12px;">Corrigendum published</h1>
        <p><strong>{_e(corrigendum_title)}</strong> for <strong>{_e(tender_title)}</strong>.</p>
        <p>{_e(impact_summary)}</p>
        <p>Check dates, eligibility and BOQ against the change before you submit.</p>
        {self._button(self._url(f"/tenders/{tender_id}/overview"), "See what changed")}
        """
        return await self._send_brevo_email(
            to_email=to_email,
            subject=f"Corrigendum: {tender_title[:60]}",
            html_content=self._base_email_shell("Corrigendum", "Tender change", inner),
            template_type="corrigendum_alert",
            tenant_id=tenant_id,
        )

    # ── 9. Pre-bid queries ──

    async def send_prebid_queries_alert(
        self, to_email: str, company_name: str, tender_title: str, query_count: int,
        tender_id: str | uuid.UUID, tenant_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        inner = f"""
        <h1 style="font-size:20px;margin:0 0 12px;">Pre-bid queries drafted</h1>
        <p>{_e(query_count)} draft queries are ready for <strong>{_e(tender_title)}</strong>. Review them before sending.</p>
        {self._button(self._url(f"/tenders/{tender_id}/overview"), "Review the queries")}
        """
        return await self._send_brevo_email(
            to_email=to_email,
            subject=f"{query_count} pre-bid queries drafted: {tender_title[:50]}",
            html_content=self._base_email_shell("Pre-bid queries", "Pre-bid queries", inner),
            template_type="prebid_queries",
            tenant_id=tenant_id,
        )

    # ── 10. Bid file ready ──

    async def send_bid_package_ready_alert(
        self, to_email: str, company_name: str, tender_title: str, tender_id: str | uuid.UUID,
        tenant_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        inner = f"""
        <h1 style="font-size:20px;margin:0 0 12px;">Your bid file is ready</h1>
        <p>The bid file for <strong>{_e(tender_title)}</strong> is ready to download. Check every document before you upload it to the portal.</p>
        {self._button(self._url(f"/tenders/{tender_id}/overview"), "Download the bid file")}
        """
        return await self._send_brevo_email(
            to_email=to_email,
            subject=f"Bid file ready: {tender_title[:60]}",
            html_content=self._base_email_shell("Bid file ready", "Bid file", inner),
            template_type="bid_package_ready",
            tenant_id=tenant_id,
        )

    # ── Brevo contacts ──

    async def sync_brevo_contact(
        self,
        email: str,
        name: str | None = None,
        company: str | None = None,
        marketing_opt_in: bool = False,
        tender_alerts_opt_in: bool = True,
        newsletter_opt_in: bool = False,
        list_ids: list[int] | None = None,
    ) -> dict[str, Any]:
        """Create or update the Brevo contact with consent attributes."""
        clean_email = email.strip().lower()
        api_key = (self.settings.brevo_api_key or "").strip()
        if not api_key:
            logger.info("brevo_contact_sync_simulated_no_api_key", email=clean_email, marketing_opt_in=marketing_opt_in)
            status = "dev_fallback" if self.settings.app_env == "development" else "not_configured"
            return {"success": status == "dev_fallback", "status": status}

        headers = {"api-key": api_key, "Content-Type": "application/json", "Accept": "application/json"}
        attributes = {
            "FIRSTNAME": name.strip() if name else clean_email.split("@")[0].capitalize(),
            "COMPANY": company.strip() if company else "",
            "MARKETING_OPT_IN": marketing_opt_in,
            "TENDER_ALERTS": tender_alerts_opt_in,
            "NEWSLETTER": newsletter_opt_in,
            "OPT_IN_DATE": datetime.now().strftime("%Y-%m-%d"),
        }
        payload: dict[str, Any] = {"email": clean_email, "attributes": attributes, "updateEnabled": True}
        if marketing_opt_in or newsletter_opt_in:  # said yes again after unsubscribing: Brevo keeps its own block until told
            payload["emailBlacklisted"] = False
        target_lists = list_ids or ([self.settings.brevo_list_id] if self.settings.brevo_list_id else None)
        if target_lists:
            payload["listIds"] = target_lists
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.post("https://api.brevo.com/v3/contacts", json=payload, headers=headers)
                if res.status_code in (200, 201, 204):
                    data = res.json() if res.content else {}
                    return {"success": True, "status": "synced", "contact_id": data.get("id")}
                err_msg = f"Brevo Contact API error {res.status_code}: {res.text[:300]}"
                logger.error("brevo_contact_sync_failed", error=err_msg, email=clean_email)
                return {"success": False, "status": "failed", "error": err_msg}
        except Exception as e:
            logger.error("brevo_contact_sync_exception", error=str(e), email=clean_email)
            return {"success": False, "status": "exception", "error": str(e)}

    async def unsubscribe_brevo_contact(self, email: str) -> dict[str, Any]:
        """Mark the contact as unsubscribed from marketing in Brevo."""
        clean_email = email.strip().lower()
        api_key = (self.settings.brevo_api_key or "").strip()
        if not api_key:
            logger.info("brevo_unsubscribe_simulated", email=clean_email)
            return {"success": True, "status": "dev_fallback"}
        headers = {"api-key": api_key, "Content-Type": "application/json", "Accept": "application/json"}
        payload = {"emailBlacklisted": True,
                   "attributes": {"MARKETING_OPT_IN": False, "TENDER_ALERTS": False, "NEWSLETTER": False}}
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.put(f"https://api.brevo.com/v3/contacts/{clean_email}", json=payload,
                                       headers=headers)
                if res.status_code in (200, 204):
                    return {"success": True, "status": "unsubscribed"}
                logger.warning("brevo_unsubscribe_failed", code=res.status_code, text=res.text[:300])
                return {"success": False, "error": res.text[:300]}
        except Exception as e:
            logger.error("brevo_unsubscribe_exception", error=str(e))
            return {"success": False, "error": str(e)}

    async def delete_brevo_contact(self, email: str) -> dict[str, Any]:
        """Remove the contact from Brevo: the person deleted their account."""
        api_key = (self.settings.brevo_api_key or "").strip()
        if not api_key:
            return {"success": True, "status": "dev_fallback"}
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.delete(f"https://api.brevo.com/v3/contacts/{quote(email.strip().lower(), safe='')}",
                                          headers={"api-key": api_key, "Accept": "application/json"})
            if res.status_code in (200, 204, 404):
                return {"success": True, "status": "deleted"}
            logger.warning("brevo_contact_delete_failed", code=res.status_code, text=res.text[:300])
            return {"success": False, "error": res.text[:300]}
        except httpx.HTTPError as e:
            logger.error("brevo_contact_delete_exception", error=str(e))
            return {"success": False, "error": str(e)}

    async def send_account_closed(self, to_email: str) -> dict[str, Any]:
        """The last message: it also warns someone whose account was deleted by another person."""
        title = "Your BidBharo account is deleted"
        inner = f"""
        <h1 style="font-size:20px;margin:0 0 12px;">{title}</h1>
        <p>Your account, your companies, their tenders and papers are deleted. We keep only payment records and invoices, as tax law requires.</p>
        <p>You will get no more messages from us. You can sign up again with this email at any time.</p>
        <p style="color:#6b7280;">If you did not do this, reply to this email today.</p>
        """
        return await self._send_brevo_email(to_email=to_email, subject=title, template_type="account_closed",
                                            html_content=self._base_email_shell(title, "Account", inner))

    # ── 11. Newsletter confirmation (double opt-in) ──

    async def send_opt_in_confirmation_email(
        self, to_email: str, name: str | None = None, company: str | None = None, confirm_url: str | None = None,
    ) -> dict[str, Any]:
        """Ask the subscriber to confirm. Nothing is subscribed until the link is clicked."""
        who = f"{name}" + (f" ({company})" if company else "") if name else "there"
        href = confirm_url or self._url("/")
        inner = f"""
        <h1 style="font-size:20px;margin:0 0 12px;">Confirm your BidBharo newsletter subscription</h1>
        <p>Hello {_e(who)},</p>
        <p>Someone asked to subscribe this address to the BidBharo newsletter: tender news and product updates, at most once a week.</p>
        {self._button(href, "Yes, subscribe me")}
        <p style="color:#6b7280;">If this was not you, ignore this email and nothing will happen.</p>
        """
        return await self._send_brevo_email(
            to_email=to_email,
            subject="Confirm your BidBharo newsletter subscription",
            html_content=self._base_email_shell("Confirm subscription", "Newsletter", inner),
            template_type="opt_in_confirmation",
        )

    # ── Saved-search daily digest ──

    async def send_team_invite(
        self, to_email: str, company_name: str, inviter: str, role: str, accept_url: str,
        tenant_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        may = {"admin": "buy credits, invite people and delete", "member": "work on tenders and spend credits",
               "viewer": "view everything, without changing it"}[role]
        inner = (f'<h1 style="font-size:20px;margin:0 0 12px;color:#013D8D;">Join {_e(company_name)} on BidBharo</h1>'
                 f"<p>{_e(inviter)} invited you to work on tenders for {_e(company_name)}. You will be able to {may}.</p>"
                 f"{self._button(accept_url, 'Accept the invite', accent=True)}"
                 f"<p>Sign in or sign up with {_e(to_email)}. The link works for 7 days. "
                 "If you did not expect this, ignore this email.</p>")
        return await self._send_brevo_email(
            to_email=to_email, subject=f"Join {company_name} on BidBharo", template_type="team_invite",
            html_content=self._base_email_shell(f"Join {company_name}", "Team invite", inner), tenant_id=tenant_id)

    async def send_tender_digest(
        self, to_email: str, sections: list[dict[str, Any]], tenant_id: uuid.UUID | None = None, related_id: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """
        note: one line of ours under the matches.
        sections: [{name, edit_link, more, items: [{title, authority, state, value, emd, closing, verdict, basis, why, link, not_for_me}]}].
        Only name, items and the listing keys are required.
        """
        total = sum(len(s["items"]) for s in sections)
        blocks = []
        for s in sections:
            rows = "".join(self._digest_row(i) for i in s["items"])
            foot = ""
            if s.get("more"):
                foot = (f'<p style="font-size:12px;color:#6b7280;">{int(s["more"])} more matched this alert today. '
                        "If that is too many, add words to leave out or a value range.</p>")
            if s.get("edit_link"):
                foot += f'<p style="font-size:12px;"><a href="{_e(s["edit_link"])}" style="color:#013D8D;">Change this alert</a></p>'
            blocks.append(f'<h2 style="font-size:15px;margin:18px 0 8px;">{_e(s["name"])} ({len(s["items"])} new)</h2>{rows}{foot}')
        first = sections[0]["items"][0]
        subject = f"{first['title'][:70].strip()}, closes {first['closing']}"
        if total > 1:
            subject += f" and {total - 1} more"
        inner = (
            f'<h1 style="font-size:20px;margin:0 0 12px;">{total} new {"tender matches" if total == 1 else "tenders match"} your alerts</h1>'
            + "".join(blocks)
            + (f'<p style="font-size:13px;">{_e(note)} <a href="{_e(self._url("/alerts"))}" style="color:#013D8D;">Your alerts</a></p>' if note else "")
            + '<p style="font-size:12px;color:#6b7280;">Whether you qualify is an estimate from the listing and standard CPWD norms. '
              "Check each tender's own conditions, dates and EMD on the portal before you bid.</p>"
        )
        return await self._send_brevo_email(
            to_email=to_email,
            subject=subject,
            html_content=self._base_email_shell("New tender matches", "Tender alerts", inner),
            template_type="tender_digest",
            tenant_id=tenant_id,
            related_id=related_id,
        )

    @staticmethod
    def _digest_row(i: dict[str, Any]) -> str:
        label, colour = {"QUALIFIED": ("You are likely to qualify", "#15803D"),
                         "DISQUALIFIED": ("Likely above your turnover or past work", "#B91C1C"),
                         "NEEDS_REVIEW": ("Open it to check your eligibility", "#B45309")}.get(
                             i.get("verdict") or "", ("Add your turnover and works to see if you qualify", "#6b7280"))
        facts = " · ".join(_e(x) for x in (
            f"Value {i['value']}", f"EMD {i['emd']}" if i.get("emd") else None, f"Closes {i['closing']}", i.get("state")) if x)
        why = f'<br><span style="font-size:12px;color:#6b7280;">Why you got this: {_e(i["why"])}</span>' if i.get("why") else ""
        no = (f' &nbsp; <a href="{_e(i["not_for_me"])}" style="color:#6b7280;">Not for me</a>') if i.get("not_for_me") else ""
        return f"""<div style="border:1px solid #E2E8F0;border-radius:10px;padding:12px 14px;margin:0 0 10px;">
          <a href="{_e(i['link'])}" style="color:#013D8D;font-weight:700;text-decoration:none;">{_e(i['title'])}</a><br>
          <span style="font-size:12px;color:#6b7280;">{_e(i.get('authority') or 'Authority not listed')}</span><br>
          <span style="font-size:13px;">{facts}</span><br>
          <span style="font-size:12px;font-weight:700;color:{colour};">{label}</span>{why}
          <div style="font-size:13px;margin-top:6px;"><a href="{_e(i['link'])}" style="color:#013D8D;font-weight:700;">See the tender</a>{no}</div>
        </div>"""

    # ── Daily reminders ──

    async def send_reminders_digest(
        self, to_email: str, items: list[dict[str, Any]], tenant_id: uuid.UUID | None = None, related_id: str | None = None,
    ) -> dict[str, Any]:
        """items: [{title, body, link}] (link is absolute), the most urgent first."""
        rows = "".join(
            f'<li style="margin:0 0 12px;"><a href="{_e(i["link"])}" style="color:#1d4ed8;font-weight:700;">'
            f'{_e(i["title"])}</a><br><span style="font-size:12px;">{_e(i["body"])}</span></li>'
            for i in items
        )
        more = len(items) - 1
        inner = (f'<h1 style="font-size:20px;margin:0 0 12px;">{_e(items[0]["title"]) if not more else f"{len(items)} things need you"}</h1>'
                 f'<ul style="padding-left:18px;">{rows}</ul>'
                 f"{self._button(items[0]['link'], 'Open the first one', accent=True)}"
                 '<p style="font-size:12px;color:#6b7280;">We remind you 7, 3 and 1 days before a tender closes and on the morning it closes. '
                 "You can choose the days in Settings.</p>")
        return await self._send_brevo_email(
            to_email=to_email,
            subject=items[0]["title"][:140] + (f" and {more} more" if more else ""),
            html_content=self._base_email_shell("Reminders", "Reminders", inner),
            template_type="reminders",
            tenant_id=tenant_id,
            related_id=related_id,
        )

    async def send_weekly_summary(
        self, to_email: str, companies: list[dict[str, Any]], related_id: str,
    ) -> dict[str, Any]:
        """companies: [{company, lines}]."""
        return await self._send_company_report(
            to_email, companies, "weekly_summary", related_id, subject="Your week ahead: deadlines, EMD and papers",
            heading="Your week ahead", badge="Weekly summary", path="/today", button="Open BidBharo")

    async def send_monthly_report(
        self, to_email: str, title: str, companies: list[dict[str, Any]], related_id: str,
    ) -> dict[str, Any]:
        """companies: [{company, lines}]."""
        return await self._send_company_report(
            to_email, companies, "monthly_roi", related_id, subject=f"{title}: your tenders",
            heading=title, badge="Monthly report", path="/tenders", button="Open my tenders")

    async def _send_company_report(
        self, to_email: str, companies: list[dict[str, Any]], template_type: str, related_id: str, *,
        subject: str, heading: str, badge: str, path: str, button: str,
    ) -> dict[str, Any]:
        """The link in the email switches off the reports only."""
        from app.services.email.tokens import make_token
        off = self._url("/api/newsletter/weekly-summary/off?token=" + make_token(to_email.strip().lower(), "weekly_summary_off", ttl_days=180))
        blocks = "".join(
            f'<h2 style="font-size:16px;margin:16px 0 8px;">{_e(c["company"])}</h2><ul style="padding-left:18px;">'
            + "".join(f'<li style="margin:0 0 8px;">{_e(line)}</li>' for line in c["lines"]) + "</ul>"
            for c in companies
        )
        inner = (f'<h1 style="font-size:20px;margin:0 0 12px;color:#013D8D;">{_e(heading)}</h1>{blocks}'
                 f"{self._button(self._url(path), button, accent=True)}")
        return await self._send_brevo_email(
            to_email=to_email, subject=subject, template_type=template_type,
            html_content=self._base_email_shell(heading, badge, inner, unsubscribe_url=off),
            related_id=related_id,
            extra_headers={"List-Unsubscribe": f"<{off}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"})

    # ── Lifecycle & growth drips ──

    async def send_lifecycle_email(
        self,
        to_email: str,
        template_type: str,
        subject: str,
        heading: str,
        paragraphs: list[str],
        cta_label: str,
        cta_url: str,
        tenant_id: uuid.UUID | None = None,
        related_id: str | None = None,
    ) -> dict[str, Any]:
        return await self._send_brevo_email(
            to_email=to_email,
            subject=subject,
            html_content=self.lifecycle_html(heading, paragraphs, cta_label, cta_url),
            template_type=template_type,
            tenant_id=tenant_id,
            related_id=related_id,
        )

    def lifecycle_html(self, heading: str, paragraphs: list[str], cta_label: str, cta_url: str) -> str:
        body = "".join(f"<p>{_e(p)}</p>" for p in paragraphs)
        inner = f'<h1 style="font-size:20px;margin:0 0 12px;color:#013D8D;">{_e(heading)}</h1>{body}{self._button(cta_url, cta_label, accent=True)}'
        return self._base_email_shell(heading, "Updates", inner)

    # ── Admin broadcast / newsletter campaign ──

    async def send_broadcast_email(
        self,
        to_email: str,
        subject: str,
        body_text: str,
        badge: str = "Announcement",
        related_id: str | None = None,
        cta_label: str | None = None,
        cta_path: str | None = None,
        tenant_id: uuid.UUID | None = None,
        test: bool = False,
    ) -> dict[str, Any]:
        paras = [line.strip() for line in (body_text or "").splitlines() if line.strip()]
        inner = f'<h1 style="font-size:20px;margin:0 0 12px;color:#013D8D;">{_e(subject)}</h1>' + "".join(
            f"<p>{_e(p)}</p>" for p in paras
        ) + self._button(self._url(cta_path or "/explore"), cta_label or "Explore BidBharo", accent=True)
        return await self._send_brevo_email(
            to_email=to_email,
            subject=subject,
            html_content=self._base_email_shell(subject, badge, inner),
            template_type="admin_test" if test else "broadcast",
            tenant_id=tenant_id,
            related_id=related_id,
        )


_email_service_singleton: EmailService | None = None


def get_email_service() -> EmailService:
    global _email_service_singleton
    if _email_service_singleton is None:
        _email_service_singleton = EmailService()
    return _email_service_singleton
