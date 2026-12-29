"""What the messages did in the last 30 days, per message, and whether the sending set-up is healthy."""
from __future__ import annotations

import hashlib
import hmac
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select

from app.core.config import get_settings
from app.models import (CompanyDocument, CreditLedgerEntry, EmailLog, EmailSuppression, LLMCall, PaymentOrder, SavedSearch, Tender, User,
                        WebhookReceipt, WhatsAppLog)
from app.services.messages import links
from app.services.messages.catalog import BY_WHATSAPP, MESSAGES
from app.services.scheduler import now_ist
from app.services.whatsapp_service import get_whatsapp_service, spent_this_month

DAYS = 30
ACTED_WITHIN = timedelta(hours=72)
SENT = ("sent", "delivered", "dev_fallback", "bounced", "complained")


def brevo_secret() -> str:
    """Part of the address Brevo reports to. Made from the app secret, so nothing has to be set up on our side."""
    return hmac.new(get_settings().app_secret_key.encode(), b"brevo-webhook", hashlib.sha256).hexdigest()[:32]


_GOALS = {
    "tender": lambda: (Tender, Tender.created_at, ()),
    "paper": lambda: (CompanyDocument, CompanyDocument.created_at, ()),
    "alert": lambda: (SavedSearch, SavedSearch.created_at, ()),
    "use": lambda: (CreditLedgerEntry, CreditLedgerEntry.created_at, (CreditLedgerEntry.operation_type.in_(
        ("daily_free_screening",)) | (CreditLedgerEntry.credits_delta < 0),)),
    "pay": lambda: (PaymentOrder, PaymentOrder.paid_at, (PaymentOrder.status == "paid",)),
}


async def by_message(db) -> dict[str, dict[str, Any]]:
    since = datetime.utcnow() - timedelta(days=DAYS)
    out: dict[str, dict[str, Any]] = {m.key: {"email": None, "whatsapp": None} for m in MESSAGES}
    rows = await db.execute(select(
        EmailLog.template_type, func.count().filter(EmailLog.status.in_(SENT)), func.count(EmailLog.delivered_at),
        func.count(EmailLog.opened_at), func.count(EmailLog.clicked_at),
        func.count().filter(EmailLog.status.in_(("failed", "bounced", "complained"))),
        func.count().filter(EmailLog.status == "held_out")).where(EmailLog.created_at >= since).group_by(EmailLog.template_type))
    for key, sent, delivered, opened, clicked, failed, held in rows.all():
        if key in out:
            out[key]["email"] = {"sent": sent, "delivered": delivered, "opened": opened, "clicked": clicked, "failed": failed,
                                 "held_out": held}
    rows = await db.execute(select(
        WhatsAppLog.template_name, func.count().filter(WhatsAppLog.status.in_(("sent", "delivered", "read"))),
        func.count(WhatsAppLog.delivered_at), func.count(WhatsAppLog.read_at), func.count().filter(WhatsAppLog.status == "failed"),
        func.count().filter(WhatsAppLog.status == "simulated")).where(WhatsAppLog.created_at >= since).group_by(WhatsAppLog.template_name))
    for name, sent, delivered, read, failed, simulated in rows.all():
        if name in BY_WHATSAPP:
            out[BY_WHATSAPP[name].key]["whatsapp"] = {"sent": sent, "delivered": delivered, "opened": read, "failed": failed,
                                                      "simulated": simulated}
    for m in MESSAGES:
        mail = out[m.key]["email"]
        if not m.goal or not mail:
            continue
        model, at, extra = _GOALS[m.goal]()
        acted = select(model.tenant_id).where(model.tenant_id == EmailLog.tenant_id, at >= EmailLog.created_at,
                                              at <= EmailLog.created_at + ACTED_WITHIN, *extra).exists()
        for name, statuses in (("acted", SENT), ("acted_held_out", ("held_out",))):
            mail[name] = (await db.execute(select(func.count()).select_from(EmailLog).where(
                EmailLog.template_type == m.key, EmailLog.created_at >= since, EmailLog.status.in_(statuses), acted))).scalar_one()
    return out


async def _searches_today(db) -> int:
    midnight = now_ist().replace(hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).replace(tzinfo=None)
    return (await db.execute(select(func.count(LLMCall.id)).where(LLMCall.provider == "itr_feed", LLMCall.created_at >= midnight))).scalar_one()


async def health(db) -> dict[str, Any]:
    s = get_settings()
    since = datetime.utcnow() - timedelta(days=DAYS)
    sent, delivered, bounced, complained, failed = (await db.execute(select(
        func.count().filter(EmailLog.status.in_(SENT)), func.count(EmailLog.delivered_at),
        func.count().filter(EmailLog.status == "bounced"), func.count().filter(EmailLog.status == "complained"),
        func.count().filter(EmailLog.status == "failed")).where(EmailLog.created_at >= since))).one()
    today = (await db.execute(select(func.count()).select_from(EmailLog).where(
        EmailLog.created_at >= datetime.utcnow() - timedelta(hours=24), EmailLog.status.in_(SENT)))).scalar_one()
    last_report = (await db.execute(select(func.max(EmailLog.delivered_at)))).scalar_one()
    wa = get_whatsapp_service().readiness()
    people = (await db.execute(select(
        func.count(), func.count().filter(User.tender_alerts_opt_in), func.count().filter(User.marketing_opt_in),
        func.count().filter(User.newsletter_opt_in), func.count().filter(User.whatsapp_opt_in),
        func.count().filter(User.whatsapp_opt_in & User.whatsapp_verified_at.is_not(None))).where(
            User.email.is_not(None), User.is_anonymous.is_(False)))).one()
    last_wa = (await db.execute(select(func.max(WebhookReceipt.received_at)).where(WebhookReceipt.provider == "whatsapp"))).scalar_one()
    return {
        "email": {"connected": s.email_enabled, "sender": s.brevo_sender_email, "reply_to": s.brevo_reply_to,
                  "sent": sent, "delivered": delivered, "bounced": bounced, "complained": complained, "failed": failed,
                  "last_24h": today, "last_report_at": last_report.isoformat() + "Z" if last_report else None,
                  "webhook_url": links.url(f"/api/messages/brevo/{brevo_secret()}"),
                  "suppressed": (await db.execute(select(func.count()).select_from(EmailSuppression))).scalar_one()},
        "whatsapp": {"mode": wa["mode"], "provider": wa["provider"], "missing_env": wa["missing_env"],
                     "spent_inr": await spent_this_month(), "last_reply_at": last_wa.isoformat() + "Z" if last_wa else None,
                     "webhook_url": links.url("/api/whatsapp/webhook")},
        "searches": {"today": await _searches_today(db), "cap": s.itr_global_daily_calls},
        "site": {**links.site_status, "url": s.public_app_url},
        "people": dict(zip(("all", "tender_alerts", "tips", "newsletter", "whatsapp", "whatsapp_verified"), people)),
    }
