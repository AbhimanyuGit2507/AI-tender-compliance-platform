import pytest
from httpx import AsyncClient, ASGITransport
from app.main import app
from app.core.database import get_session_factory
from app.core.security import create_access_token
from app.models import Tenant, User
import uuid


async def _real_user(tenant_id: uuid.UUID, user_id: uuid.UUID, role: str) -> None:
    """Tokens are checked against the users table (token_version), so the user must exist."""
    async with get_session_factory()() as db:
        db.add(Tenant(id=tenant_id, name="Razorpay Test Co"))
        await db.flush()
        db.add(User(id=user_id, tenant_id=tenant_id, email=f"rzp_{uuid.uuid4().hex[:8]}@example.in", role=role))
        await db.commit()


@pytest.mark.asyncio
async def test_razorpay_create_order_aliases(monkeypatch):
    # Demo orders exist only on a development server that opts in (no Razorpay keys in tests).
    from app.core.config import get_settings
    for name, value in (("app_env", "development"), ("allow_demo_checkout", True),
                        ("razorpay_key_id", ""), ("razorpay_key_secret", "")):
        monkeypatch.setattr(get_settings(), name, value)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        tenant_id = uuid.uuid4()
        user_id = uuid.uuid4()
        await _real_user(tenant_id, user_id, "admin")
        token = create_access_token(user_id=user_id, tenant_id=tenant_id, role="admin")

        headers = {"Authorization": f"Bearer {token}"}

        # 1. Test single_pack
        res = await client.post("/api/plans/razorpay/create-order", json={"plan_id": "single_pack"}, headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert data["amount_inr"] == 199.0
        assert data["credits"] == 100
        assert data["currency"] == "INR"

        # 2. Test growth alias
        res_growth = await client.post("/api/plans/razorpay/create-order", json={"plan_id": "growth"}, headers=headers)
        assert res_growth.status_code == 200
        data_growth = res_growth.json()
        assert data_growth["amount_inr"] == 499.0
        assert data_growth["credits"] == 500

        # 3. Test pro_contractor
        res_pro = await client.post("/api/plans/razorpay/create-order", json={"plan_id": "pro_contractor"}, headers=headers)
        assert res_pro.status_code == 200
        data_pro = res_pro.json()
        assert data_pro["amount_inr"] == 999.0
        assert data_pro["credits"] == 1500

        # 4. Test invalid plan
        res_invalid = await client.post("/api/plans/razorpay/create-order", json={"plan_id": "unknown_plan_xyz"}, headers=headers)
        assert res_invalid.status_code == 400


@pytest.mark.asyncio
async def test_razorpay_tax_invoice_endpoint():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        tenant_id = uuid.uuid4()
        user_id = uuid.uuid4()
        await _real_user(tenant_id, user_id, "admin")
        token = create_access_token(user_id=user_id, tenant_id=tenant_id, role="admin")

        headers = {"Authorization": f"Bearer {token}"}

        # Test invoice details
        test_inv = "INV-202611-TEST01"
        res = await client.get(f"/api/plans/invoice/{test_inv}", headers=headers)
        # Note: If tenant does not exist in test DB, it returns 404
        assert res.status_code in (200, 404)
        if res.status_code == 200:
            inv = res.json()
            assert inv["invoice_no"] == test_inv
            assert inv["invoice_type"] == "INVOICE"
            assert inv["financials"]["gst_applicable"] is False


@pytest.mark.asyncio
async def test_razorpay_security_guards():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        tenant_id = uuid.uuid4()
        user_id = uuid.uuid4()

        # 1. Gateway config endpoint never leaks secret and returns structured readiness
        cfg_res = await client.get("/api/plans/razorpay/config")
        assert cfg_res.status_code == 200
        cfg = cfg_res.json()
        assert "configured" in cfg
        assert "checkout_flow" in cfg
        assert "key_secret" not in str(cfg)

        # 2. /api/plans/top-up is retired (410) for everyone; admin credits go through /api/admin/tenants/{id}/credits
        await _real_user(tenant_id, user_id, "member")
        contractor_token = create_access_token(user_id=user_id, tenant_id=tenant_id, role="member")
        topup_res = await client.post(
            "/api/plans/top-up",
            json={"credits": 10000, "plan_tier": "pro_contractor"},
            headers={"Authorization": f"Bearer {contractor_token}"},
        )
        assert topup_res.status_code == 410
        assert topup_res.json()["detail"]["code"] == "use_admin_credits"

        # 3. Verify payment rejects fabricated order IDs not created by backend
        verify_res = await client.post(
            "/api/plans/razorpay/verify-payment",
            json={
                "razorpay_order_id": "order_forged_123",
                "razorpay_payment_id": "pay_forged_123",
                "razorpay_signature": "fake",
                "plan_id": "pro_contractor",
            },
            headers={"Authorization": f"Bearer {contractor_token}"},
        )
        assert verify_res.status_code in (400, 404)


@pytest.mark.asyncio
async def test_webhook_capture_sends_single_receipt_then_verify_does_not_duplicate(monkeypatch):
    """PLAN-4 A8: browser closed, webhook settles first and sends the receipt; verify later sends none."""
    import hashlib
    import hmac
    import json

    import httpx
    import respx

    from app.core.config import Settings, get_settings
    from app.models import PaymentOrder

    s = get_settings()
    for name, value in (("razorpay_webhook_secret", "whsec_rcpt"), ("razorpay_key_id", "rzp_test_x"),
                        ("razorpay_key_secret", "ks_x"), ("brevo_api_key", "test-brevo-key"),
                        ("app_env", "development")):
        monkeypatch.setattr(s, name, value)
    for name in ("brevo_sender_email", "brevo_sender_name", "brevo_reply_to"):
        monkeypatch.setattr(s, name, Settings.model_fields[name].default)

    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    await _real_user(tenant_id, user_id, "owner")
    order_id, payment_id = f"order_{uuid.uuid4().hex[:14]}", f"pay_{uuid.uuid4().hex[:14]}"
    async with get_session_factory()() as db:
        db.add(PaymentOrder(tenant_id=tenant_id, user_id=user_id, plan_id="growth_pack", plan_name="Growth",
                            order_id=order_id, receipt="r", amount_paise=49900, amount_inr=499,
                            credits_to_grant=500, mode="razorpay", status="created"))
        await db.commit()

    body = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {
        "id": payment_id, "order_id": order_id, "amount": 49900, "method": "upi"}}}}).encode()
    sig = hmac.new(b"whsec_rcpt", body, hashlib.sha256).hexdigest()
    verify_sig = hmac.new(b"ks_x", f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
    token = create_access_token(user_id=user_id, tenant_id=tenant_id, role="owner")

    with respx.mock(assert_all_called=False) as mock:
        brevo = mock.post("https://api.brevo.com/v3/smtp/email").mock(
            return_value=httpx.Response(201, json={"messageId": "<r@x>"}))
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            hook = await client.post("/api/plans/razorpay/webhook", content=body,
                                     headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"})
            again = await client.post("/api/plans/razorpay/webhook", content=body,
                                      headers={"X-Razorpay-Signature": sig, "Content-Type": "application/json"})
            verify = await client.post("/api/plans/razorpay/verify-payment", headers={"Authorization": f"Bearer {token}"},
                                       json={"razorpay_order_id": order_id, "razorpay_payment_id": payment_id,
                                             "razorpay_signature": verify_sig})
    assert (hook.status_code, again.status_code, verify.status_code) == (200, 200, 200)
    receipts = [json.loads(c.request.content) for c in brevo.calls]
    receipts = [r for r in receipts if "Receipt" in r["subject"]]
    assert len(receipts) == 1
    assert receipts[0]["to"][0]["email"].startswith("rzp_")
