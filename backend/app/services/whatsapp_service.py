"""
BidBharo — Pluggable WhatsApp Business Adapter & Dual-Channel Notification Dispatcher.

Providers via env var `WHATSAPP_PROVIDER`:
  - `disabled` (default): dry-run mode — validates phone/template and logs every message to `whatsapp_logs`
  - `meta_cloud`: WhatsApp Business Cloud API (Graph v20.0)
  - `interakt`: Interakt template messaging API
  - `wati`: Wati sendTemplateMessage API

Strict consent: transactional/alert sends only go out when `user.whatsapp_opt_in` is True and phone is valid E.164.
"""
from __future__ import annotations

import re
import uuid
from datetime import timezone
from typing import Any

import httpx
import structlog
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.database import db_session
from app.models import WhatsAppLog
from app.services.messages.catalog import BY_WHATSAPP
from app.services.messages.control import get_control, is_on
from app.services.messages.prefs import wants_whatsapp
from app.services.scheduler import now_ist

logger = structlog.get_logger(__name__)

# Pre-built template specifications ready to register in Meta Business Manager / Interakt / Wati.
WHATSAPP_TEMPLATES: dict[str, dict[str, Any]] = {
    "tender_ready_alert": {
        "category": "UTILITY",
        "params": ["tender_title", "estimated_value", "readiness_score", "link"],
        "body_preview": "Your tender *{{1}}* has been analyzed (Est. Value: {{2}}, Readiness: {{3}}%). View summary: {{4}}",
    },
    # Meta lists "a new match for your saved search" under marketing, "even if requested by users".
    "tender_digest_alert": {
        "category": "MARKETING",
        "params": ["match_count", "top_title", "link"],
        "body_preview": "{{1}} new tenders match your alerts on BidBharo. First: *{{2}}*. See them: {{3}} Reply STOP to stop.",
    },
    "offer_update": {
        "category": "MARKETING",
        "params": ["name", "message", "link"],
        "body_preview": "Hello {{1}}, news from BidBharo: {{2}}. Read more: {{3}} Reply STOP to stop.",
    },
    "deadline_reminder": {
        "category": "UTILITY",
        "params": ["reminder_count", "first_title", "link"],
        "body_preview": "BidBharo reminder: {{1}} item(s) need attention, starting with *{{2}}*. Review: {{3}}",
    },
    "corrigendum_alert": {
        "category": "UTILITY",
        "params": ["tender_title", "corrigendum_title", "link"],
        "body_preview": "Corrigendum published for *{{1}}*: {{2}}. Review changes before bidding: {{3}}",
    },
    "bid_package_ready": {
        "category": "UTILITY",
        "params": ["tender_title", "link"],
        "body_preview": "Your BidBharo submission package for *{{1}}* is ready to download: {{2}}",
    },
    "low_credits_alert": {
        "category": "UTILITY",
        "params": ["balance", "link"],
        "body_preview": "Low credit alert: your BidBharo account has {{1}} credits left. Top up anytime: {{2}}",
    },
    "otp_verification": {
        "category": "AUTHENTICATION",
        "params": ["otp_code"],
        "body_preview": "{{1}} is your BidBharo verification code. Do not share this code with anyone.",
    },
}


PARAM_MAX = 600  # what the campaign form allows; Meta takes 1024 letters for the whole message

# Meta's price per delivered message in India from 1 Oct 2026 (INR rate card), with 18% GST.
DEADLINES_KEEP = 0.2  # this share of the monthly budget is left for deadlines: new tenders and offers stop before it
PRICE_INR = {"MARKETING": 0.8631 * 1.18, "UTILITY": 0.115 * 1.18, "AUTHENTICATION": 0.115 * 1.18}


async def spent_this_month() -> float:
    """Our estimate of this month's Meta charges, from what was sent. A provider's own fee is not in it."""
    start = now_ist().replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).replace(tzinfo=None)
    async with db_session() as db:
        rows = (await db.execute(select(WhatsAppLog.template_name, func.count(WhatsAppLog.id)).where(
            WhatsAppLog.created_at >= start, WhatsAppLog.status.in_(("sent", "delivered", "read")))
            .group_by(WhatsAppLog.template_name))).all()
    return round(sum(n * PRICE_INR.get((WHATSAPP_TEMPLATES.get(name) or {}).get("category", "UTILITY"), 0) for name, n in rows), 2)


def normalize_indian_phone(raw: str | None) -> str | None:
    """Normalize Indian/E.164 phone number to '+91XXXXXXXXXX' format, or None if invalid."""
    if not raw:
        return None
    digits = re.sub(r"\D", "", str(raw))
    if len(digits) == 10 and digits[0] in "6789":
        return f"+91{digits}"
    if len(digits) == 12 and digits.startswith("91") and digits[2] in "6789":
        return f"+{digits}"
    if 10 <= len(digits) <= 15 and str(raw).strip().startswith("+"):
        return f"+{digits}"
    return None


def _meta_lang_code(lang: str) -> str:
    return "hi" if lang in ("hi", "hinglish") else "en_US"


class WhatsAppService:
    def __init__(self) -> None:
        self.settings = get_settings()

    def readiness(self) -> dict[str, Any]:
        s = self.settings
        provider = (s.whatsapp_provider or "disabled").lower()
        configured = False
        missing: list[str] = []
        if provider == "meta_cloud":
            if not (s.whatsapp_access_token or s.whatsapp_api_key):
                missing.append("WHATSAPP_ACCESS_TOKEN")
            if not s.whatsapp_phone_number_id:
                missing.append("WHATSAPP_PHONE_NUMBER_ID")
            configured = not missing
        elif provider == "interakt":
            if not s.whatsapp_api_key:
                missing.append("WHATSAPP_API_KEY")
            configured = not missing
        elif provider == "wati":
            if not (s.whatsapp_access_token or s.whatsapp_api_key):
                missing.append("WHATSAPP_ACCESS_TOKEN")
            if not s.whatsapp_base_url:
                missing.append("WHATSAPP_BASE_URL")
            configured = not missing
        return {
            "provider": provider,
            "mode": "live" if (provider != "disabled" and configured) else "dry_run",
            "configured": configured,
            "missing_env": missing,
            "webhook_verify_configured": bool(s.whatsapp_webhook_verify_token),
            "templates": [
                {"name": name, **spec} for name, spec in WHATSAPP_TEMPLATES.items()
            ],
        }

    async def _log(
        self,
        *,
        recipient_phone: str,
        provider: str,
        template_name: str,
        language: str,
        params: list[str],
        status: str,
        tenant_id: uuid.UUID | None = None,
        user_id: uuid.UUID | None = None,
        provider_message_id: str | None = None,
        error_message: str | None = None,
        related_id: str | None = None,
    ) -> None:
        try:
            async with db_session() as db:
                db.add(WhatsAppLog(
                    id=uuid.uuid4(),
                    tenant_id=tenant_id,
                    user_id=user_id,
                    recipient_phone=recipient_phone[:24],
                    provider=provider[:32],
                    template_name=template_name[:80],
                    language=(language or "en")[:16],
                    params_jsonb=params,
                    status=status[:24],
                    provider_message_id=provider_message_id[:128] if provider_message_id else None,
                    error_message=error_message[:1000] if error_message else None,
                    related_id=related_id[:128] if related_id else None,
                ))
                await db.commit()
        except Exception as exc:
            logger.error("whatsapp_log_persist_failed", error=str(exc)[:200])

    async def send_template(
        self,
        phone: str | None,
        template_name: str,
        params: list[Any],
        *,
        language: str = "en",
        tenant_id: uuid.UUID | None = None,
        user_id: uuid.UUID | None = None,
        related_id: str | None = None,
    ) -> dict[str, Any]:
        norm_phone = normalize_indian_phone(phone)
        if not norm_phone:
            return {"success": False, "status": "invalid_phone", "error": "Invalid phone number"}
        if template_name not in WHATSAPP_TEMPLATES:
            return {"success": False, "status": "unknown_template", "error": f"Unknown template: {template_name}"}

        # A line break, a tab or a run of spaces (portal titles have them) makes Meta refuse the whole message.
        str_params = [" ".join(str(p or "").split())[:PARAM_MAX] for p in params]
        provider = (self.settings.whatsapp_provider or "disabled").lower()
        info = self.readiness()

        if info["mode"] != "live":
            await self._log(
                recipient_phone=norm_phone,
                provider=provider,
                template_name=template_name,
                language=language,
                params=str_params,
                status="simulated",
                tenant_id=tenant_id,
                user_id=user_id,
                related_id=related_id,
            )
            logger.info("whatsapp_simulated", template=template_name, phone=norm_phone[-4:], provider=provider)
            return {"success": True, "status": "simulated", "provider": provider}

        if WHATSAPP_TEMPLATES[template_name]["category"] != "AUTHENTICATION":
            limit = (await get_control()).whatsapp_monthly_inr
            share = 1 - DEADLINES_KEEP if WHATSAPP_TEMPLATES[template_name]["category"] == "MARKETING" else 1
            if await spent_this_month() >= limit * share:
                logger.warning("whatsapp_monthly_limit_reached", limit_inr=limit, template=template_name)
                return {"success": False, "status": "monthly_limit", "error": f"This month's WhatsApp limit of Rs {limit} is used up"}

        try:
            msg_id = await self._dispatch_live(provider, norm_phone, template_name, str_params, language)
            await self._log(
                recipient_phone=norm_phone,
                provider=provider,
                template_name=template_name,
                language=language,
                params=str_params,
                status="sent",
                tenant_id=tenant_id,
                user_id=user_id,
                provider_message_id=msg_id,
                related_id=related_id,
            )
            return {"success": True, "status": "sent", "provider": provider, "message_id": msg_id}
        except Exception as exc:
            err = str(exc)[:500]
            logger.error("whatsapp_send_failed", provider=provider, template=template_name, error=err)
            await self._log(
                recipient_phone=norm_phone,
                provider=provider,
                template_name=template_name,
                language=language,
                params=str_params,
                status="failed",
                tenant_id=tenant_id,
                user_id=user_id,
                error_message=err,
                related_id=related_id,
            )
            return {"success": False, "status": "failed", "provider": provider, "error": err}

    async def _dispatch_live(
        self, provider: str, phone: str, template_name: str, params: list[str], language: str
    ) -> str | None:
        s = self.settings
        digits = phone.lstrip("+")
        async with httpx.AsyncClient(timeout=10.0) as client:
            if provider == "meta_cloud":
                token = s.whatsapp_access_token or s.whatsapp_api_key
                url = (s.whatsapp_base_url or f"https://graph.facebook.com/v20.0/{s.whatsapp_phone_number_id}/messages")
                payload = {
                    "messaging_product": "whatsapp",
                    "to": digits,
                    "type": "template",
                    "template": {
                        "name": template_name,
                        "language": {"code": _meta_lang_code(language)},
                        "components": [
                            {
                                "type": "body",
                                "parameters": [{"type": "text", "text": p} for p in params],
                            }
                        ],
                    },
                }
                res = await client.post(url, json=payload, headers={"Authorization": f"Bearer {token}"})
                res.raise_for_status()
                data = res.json() if res.content else {}
                msgs = data.get("messages") or []
                return msgs[0].get("id") if msgs else None

            if provider == "interakt":
                url = s.whatsapp_base_url or "https://api.interakt.ai/v1/public/message/"
                cc = "91" if digits.startswith("91") and len(digits) == 12 else ""
                num = digits[2:] if cc else digits
                payload = {
                    "countryCode": f"+{cc}" if cc else "+",
                    "phoneNumber": num,
                    "type": "Template",
                    "template": {
                        "name": template_name,
                        "languageCode": "hi" if language in ("hi", "hinglish") else "en",
                        "bodyValues": params,
                    },
                }
                res = await client.post(
                    url,
                    json=payload,
                    headers={"Authorization": f"Basic {s.whatsapp_api_key}", "Content-Type": "application/json"},
                )
                res.raise_for_status()
                data = res.json() if res.content else {}
                return str(data.get("id") or "") or None

            if provider == "wati":
                base = s.whatsapp_base_url.rstrip("/")
                url = f"{base}/api/v1/sendTemplateMessage?whatsappNumber={digits}"
                payload = {
                    "template_name": template_name,
                    "broadcast_name": f"bidbharo_{template_name}",
                    "parameters": [{"name": str(i + 1), "value": p} for i, p in enumerate(params)],
                }
                token = s.whatsapp_access_token or s.whatsapp_api_key
                res = await client.post(url, json=payload, headers={"Authorization": f"Bearer {token}"})
                res.raise_for_status()
                data = res.json() if res.content else {}
                return str(data.get("info") or "") or None

        raise ValueError(f"Unsupported WhatsApp provider: {provider}")

    async def reply(self, phone: str, text: str) -> bool:
        """Answer someone who just wrote to us (allowed for 24 hours after their message). Meta Cloud only."""
        s = self.settings
        if self.readiness()["mode"] != "live" or s.whatsapp_provider != "meta_cloud":
            return False
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                res = await client.post(
                    s.whatsapp_base_url or f"https://graph.facebook.com/v20.0/{s.whatsapp_phone_number_id}/messages",
                    json={"messaging_product": "whatsapp", "to": phone.lstrip("+"), "type": "text", "text": {"body": text[:4000]}},
                    headers={"Authorization": f"Bearer {s.whatsapp_access_token or s.whatsapp_api_key}"})
                res.raise_for_status()
            return True
        except httpx.HTTPError as exc:
            logger.warning("whatsapp_reply_failed", error=str(exc)[:200])
            return False


_wa_singleton: WhatsAppService | None = None


def get_whatsapp_service() -> WhatsAppService:
    global _wa_singleton
    if _wa_singleton is None:
        _wa_singleton = WhatsAppService()
    return _wa_singleton


async def notify_user_whatsapp(
    user,
    template_name: str,
    params: list[Any],
    *,
    related_id: str | None = None,
) -> dict[str, Any] | None:
    """Send one message if this person wants this kind on WhatsApp, the admin has it on, and the number is proven theirs."""
    message = BY_WHATSAPP.get(template_name)
    if not user or not wants_whatsapp(user, message.stream if message else None):
        return None
    if message and not await is_on(message.key, "whatsapp"):
        return None
    svc = get_whatsapp_service()
    if svc.readiness()["mode"] == "live" and getattr(user, "whatsapp_verified_at", None) is None:
        return None  # typed in Settings but never confirmed from the phone: it may be somebody else's number
    return await svc.send_template(
        user.whatsapp_phone,
        template_name,
        params,
        language=getattr(user, "preferred_language", "en") or "en",
        tenant_id=getattr(user, "tenant_id", None),
        user_id=getattr(user, "id", None),
        related_id=related_id,
    )

