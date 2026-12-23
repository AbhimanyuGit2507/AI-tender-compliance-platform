"""Unit & integration tests for Phase 1: WhatsApp adapter, STOP webhook, branded email headers,
RFC 8058 unsubscribe, lifecycle drips, and Admin comms overview/broadcast."""
from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.core.security import create_access_token
from app.main import app
from app.models import EmailCampaign, EmailLog, PaymentOrder, Tenant, User, WhatsAppLog
from app.services.email.tokens import make_token
from app.services.email_service import get_email_service
from app.services.lifecycle_emails import run_lifecycle_emails
from app.services.whatsapp_service import WhatsAppService, normalize_indian_phone, notify_user_whatsapp


def test_normalize_indian_phone():
    assert normalize_indian_phone("9876543210") == "+919876543210"
    assert normalize_indian_phone("+91 98765-43210") == "+919876543210"
    assert normalize_indian_phone("919876543210") == "+919876543210"
    assert normalize_indian_phone("12345") is None
    assert normalize_indian_phone(None) is None


def test_email_shell_branding_and_rfc8058_headers():
    svc = get_email_service()
    unsub = svc._unsubscribe_url("user@example.com")
    html = svc._base_email_shell("Test", "Badge", "<p>Hello</p>", unsubscribe_url=unsub)
    assert "#013D8D" in html
    assert "#EC4F01" in html
    assert "Unsubscribe" in html
    headers = svc._list_unsub_headers("user@example.com")
    assert headers["List-Unsubscribe"].startswith("<")
    assert headers["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"


@pytest.mark.asyncio
async def test_whatsapp_dry_run_logs_and_stop_webhook(monkeypatch):
    sf = get_session_factory()
    tenant_id = uuid.uuid4()
    user_id = uuid.uuid4()
    email = f"wa-{uuid.uuid4().hex[:8]}@example.com"
    phone = f"+9198{str(uuid.uuid4().int)[:8]}"
    async with sf() as db:
        db.add(Tenant(id=tenant_id, name="WA Test Co", credit_balance=100))
        await db.flush()
        db.add(User(
            id=user_id,
            tenant_id=tenant_id,
            email=email,
            role="owner",
            email_verified=True,
            whatsapp_phone=phone,
            whatsapp_opt_in=True,
            preferred_language="hinglish",
        ))
        await db.commit()

    try:
        svc = WhatsAppService()
        res = await svc.send_template(
            phone, "tender_ready_alert", ["NHAI Highway", "₹5 Cr", "85", "https://bidbharo.com/tenders/1"],
            language="hinglish", tenant_id=tenant_id, user_id=user_id,
        )
        assert res["success"] is True
        assert res["status"] == "simulated"

        class FakeUser:
            whatsapp_opt_in = False
            whatsapp_phone = phone
        assert await notify_user_whatsapp(FakeUser(), "tender_ready_alert", ["a", "b", "c", "d"]) is None

        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            body = json.dumps({
                "entry": [{"changes": [{"value": {"messages": [{"from": phone.lstrip("+"), "text": {"body": "STOP"}}]}}]}]
            }).encode()
            monkeypatch.setattr(get_settings(), "whatsapp_app_secret", "s")
            r = await client.post("/api/whatsapp/webhook", content=body, headers={
                "X-Hub-Signature-256": "sha256=" + hmac.new(b"s", body, hashlib.sha256).hexdigest()})
        assert r.status_code == 200
        assert r.json()["updated"] >= 1

        async with sf() as db:
            u = await db.get(User, user_id)
            assert u.whatsapp_opt_in is False
            log_row = (await db.execute(
                select(WhatsAppLog).where(WhatsAppLog.user_id == user_id)
            )).scalar_one_or_none()
            assert log_row is not None
            assert log_row.status == "simulated"
    finally:
        async with sf() as db:
            await db.execute(delete(WhatsAppLog).where(WhatsAppLog.user_id == user_id))
            await db.execute(delete(User).where(User.id == user_id))
            await db.execute(delete(Tenant).where(Tenant.id == tenant_id))
            await db.commit()


@pytest.mark.asyncio
async def test_channel_prefs_and_admin_comms_and_unsubscribe():
    sf = get_session_factory()
    tenant_id = uuid.uuid4()
    admin_id = uuid.uuid4()
    email = f"admin-comms-{uuid.uuid4().hex[:8]}@example.com"
    order_id = f"ord_{uuid.uuid4().hex[:10]}"
    async with sf() as db:
        db.add(Tenant(id=tenant_id, name="Comms Admin Co", credit_balance=50))
        await db.flush()
        db.add(User(
            id=admin_id,
            tenant_id=tenant_id,
            email=email,
            role="superadmin",
            email_verified=True,
            created_at=datetime.utcnow() - timedelta(days=2),
        ))
        db.add(PaymentOrder(
            id=uuid.uuid4(),
            tenant_id=tenant_id,
            user_id=admin_id,
            plan_id="single",
            plan_name="Single Tender",
            order_id=order_id,
            receipt=f"rcpt_{order_id[-8:]}",
            amount_paise=19900,
            amount_inr=199,
            credits_to_grant=100,
            status="created",
            created_at=datetime.utcnow() - timedelta(hours=3),
        ))
        await db.commit()

    token = create_access_token(user_id=admin_id, tenant_id=tenant_id, role="superadmin")
    hdr = {"Authorization": f"Bearer {token}"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            p = await client.patch("/api/whatsapp/preferences", json={
                "whatsapp_phone": "9876543210",
                "whatsapp_opt_in": True,
                "preferred_language": "hi",
            }, headers=hdr)
            assert p.status_code == 200
            assert p.json()["whatsapp_phone"] == "+919876543210"
            assert p.json()["preferred_language"] == "hi"

            ov = await client.get("/api/admin/comms/overview", headers=hdr)
            assert ov.status_code == 200
            assert "whatsapp" in ov.json()
            assert "segments" in ov.json()

            bc = await client.post("/api/admin/comms/broadcast", json={
                "subject": "BidBharo Test Update",
                "body": "Paragraph one.\n\nParagraph two.",
                "segment": "newsletter",
                "test_only": True,
            }, headers=hdr)
            assert bc.status_code == 200
            assert bc.json()["test_only"] is True
            assert bc.json()["recipient"] == email

            res1 = await run_lifecycle_emails()
            assert isinstance(res1, dict)
            res2 = await run_lifecycle_emails()
            assert res2["abandoned"] == 0

            unsub_token = make_token(email, "newsletter_unsubscribe", ttl_days=10)
            ug = await client.get(f"/api/newsletter/unsubscribe?token={unsub_token}")
            assert ug.status_code == 200
            assert "Unsubscribed" in ug.text
            up = await client.post(f"/api/newsletter/unsubscribe?token={unsub_token}")
            assert up.status_code == 200
            assert up.json()["success"] is True
    finally:
        async with sf() as db:
            await db.execute(delete(EmailLog).where(EmailLog.recipient_email == email))
            await db.execute(delete(EmailCampaign).where(EmailCampaign.created_by == admin_id))
            await db.execute(delete(PaymentOrder).where(PaymentOrder.order_id == order_id))
            await db.execute(delete(User).where(User.id == admin_id))
            await db.execute(delete(Tenant).where(Tenant.id == tenant_id))
            await db.commit()
