"""Second audit (28 Dec 2026): refunds after expiry, the annual pass, company details confirmed with one tap, invites, limits."""
from __future__ import annotations

import asyncio
import base64
import io
import json
import sys
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.core.config import get_settings
from app.models import CreditLedgerEntry, Notification, PaymentOrder, Tenant, Tender, User
from app.services import credits as credits_svc
from app.services import memberships
from app.services.llm_router import LLMResponse, LLMRouter
from tests.platform_helpers import WEBHOOK_SECRET, auth, buy, client, company, db_session, join, wallet, webhook

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _secret(monkeypatch):
    monkeypatch.setattr(get_settings(), "razorpay_webhook_secret", WEBHOOK_SECRET)


@pytest.fixture
def answer(monkeypatch):
    box = {"json": {}}

    async def complete(self, tier, messages, **kw):
        return LLMResponse(content=json.dumps(box["json"]), model_id="fake", tier=tier, input_tokens=1, output_tokens=1, latency_ms=1, cost_inr=0.0)

    monkeypatch.setattr(LLMRouter, "complete", complete)
    return box


async def add(c, token, text, name, doc_type, category, **data):
    r = await c.post("/api/company/documents", headers=auth(token), files={"file": (name, text.encode())},
                     data={"doc_type": doc_type, "category": category, **data})
    assert r.status_code == 201, r.text
    return r.json()


async def waiting(c, token):
    return (await c.get("/api/company/pending", headers=auth(token))).json()


async def vault(c, token):
    return (await c.get("/api/company/vault", headers=auth(token))).json()


def refund(pay, paise):
    return {"id": f"rfnd_{uuid.uuid4().hex[:12]}", "payment_id": pay, "amount": paise}


# ── Credits ──

async def _expire_now(tenant_id, payment_id):
    from app.services.credit_expiry import run_credit_expiry
    async with db_session() as db:
        await db.execute(update(CreditLedgerEntry).where(CreditLedgerEntry.idempotency_key == f"rzp-{payment_id}")
                         .values(expires_at=datetime.utcnow() - timedelta(days=1)))
        await db.commit()
    await run_credit_expiry()
    async with db_session() as db:
        await db.execute(update(Notification).where(Notification.tenant_id == tenant_id).values(created_at=datetime.utcnow() - timedelta(days=8)))
        await db.commit()
    await run_credit_expiry()


async def test_refund_of_an_expired_pack_leaves_the_credits_of_other_packs_alone():
    tenant_id, user_id, token = await company()
    async with client() as c:
        _, old = await buy(c, tenant_id, user_id)
        async with db_session() as db:
            db.add(Tender(id=(tid := uuid.uuid4()), tenant_id=tenant_id, title="T", status="ready"))
            await db.flush()
            await credits_svc.charge(db, tenant_id, user_id, "bid_file", tid)
            await db.commit()
        await _expire_now(tenant_id, old)
        assert await wallet(tenant_id) == (0, 0)
        await buy(c, tenant_id, user_id)
        # 440 of the 500 expired unused: only the 60 that were used can still be taken back.
        await webhook(c, "refund.processed", refund=refund(old, 24950))
        assert await wallet(tenant_id) == (500, 500)
        await webhook(c, "refund.processed", refund=refund(old, 24950))
        assert await wallet(tenant_id) == (440, 440)
        assert (await c.get("/api/plans/credits", headers=auth(token))).json()["credits_owed"] == 0


async def test_refunding_the_first_of_two_annual_passes_leaves_one_year():
    tenant_id, user_id, token = await company()

    async def until():
        got = (await c.get("/api/plans/credits", headers=auth(token))).json()["annual_pass"]
        return (datetime.fromisoformat(got["expires_at"].rstrip("Z")) - datetime.utcnow()).days if got["active"] else 0

    async with client() as c:
        _, first = await buy(c, tenant_id, user_id, plan_id="annual_alerts", amount_inr=4999)
        await buy(c, tenant_id, user_id, plan_id="annual_alerts", amount_inr=4999)
        assert await until() in (729, 730)
        dispute = {"id": f"disp_{uuid.uuid4().hex[:10]}", "payment_id": first, "amount": 499900}
        await webhook(c, "payment.dispute.created", dispute=dispute)
        assert await until() in (364, 365)
        await webhook(c, "payment.dispute.won", dispute=dispute)
        assert await until() in (729, 730)
        await webhook(c, "refund.processed", refund=refund(first, 499900))
        assert await until() in (364, 365)


async def test_billing_never_names_an_expiry_date_that_has_passed():
    """A failed charge of a pack that has expired gives its credits back; they stay, and have no date to show."""
    tenant_id, user_id, token = await company()
    async with client() as c:
        _, old = await buy(c, tenant_id, user_id)
        async with db_session() as db:
            db.add(Tender(id=(tid := uuid.uuid4()), tenant_id=tenant_id, title="T", status="ready"))
            await db.flush()
            await credits_svc.charge(db, tenant_id, user_id, "bid_file", tid)
            await db.commit()
        await _expire_now(tenant_id, old)
        async with db_session() as db:
            await credits_svc.refund(db, tenant_id, tid, "bid_file", "compile_failed")
            await db.commit()
        got = (await c.get("/api/plans/credits", headers=auth(token))).json()
    assert got["available_credits"] == 60 and got["expires_at"] is None


async def test_an_invoice_names_the_buyer_whoever_opens_it():
    tenant_id, user_id, token = await company(email=f"buyer_{uuid.uuid4().hex[:8]}@example.in")
    _, other, _ = await company()
    other_token = await join(other, tenant_id, "viewer")
    async with client() as c:
        order_id, _ = await buy(c, tenant_id, user_id)
        async with db_session() as db:
            no = (await db.execute(select(PaymentOrder.invoice_no).where(PaymentOrder.order_id == order_id))).scalar_one()
        mine, theirs = [(await c.get(f"/api/plans/invoice/{no}", headers=auth(t))).json()["buyer"]["email"] for t in (token, other_token)]
    assert mine == theirs and mine.startswith("buyer_")


# ── Company details ──

async def test_one_yes_never_replaces_what_was_typed_after_the_paper_was_read(answer):
    _, _, token = await company()
    async with client() as c:
        answer["json"] = {"turnover_years": [{"year": 2025, "value_inr": 39810000}, {"year": 2024, "value_inr": 31245000}]}
        await add(c, token, "Turnover 2024-25 Rs. 3,98,10,000 and 2023-24 Rs. 3,12,45,000 as certified", "a.txt", "ca_turnover_cert", "financial")
        await c.put("/api/company/vault", headers=auth(token), json={"turnovers": [{"year": 2025, "value_inr": 45000000}]})
        rows = {p["fields"]["year"]: p for p in await waiting(c, token)}
        r = (await c.post("/api/company/pending/confirm-all", headers=auth(token), json={"ids": [p["id"] for p in rows.values()]})).json()
        assert {t["year"]: t["value_inr"] for t in (await vault(c, token))["turnovers"]} == {2025: 45000000, 2024: 31245000}
        assert r == {"confirmed": 1, "waiting": 1}
        assert (rows[2025]["sure"], rows[2024]["sure"]) == (False, True) and rows[2025]["replaces"]


CERT = ("Completion Certificate\nName of work: Construction of CC road and drain at Pen, District Raigad\n"
        "Client: Public Works Division Pen\nValue of work done Rs. 1,20,00,000\nDate of completion 31/03/2024\n")
WORK = {"name": "Construction of CC road and drain at Pen, District Raigad", "client": "Public Works Division Pen", "value_inr": 12000000,
        "completion_date": "2024-03-31"}


async def test_the_same_work_typed_and_read_from_its_certificate_counts_once(answer):
    """A tender that asks for two similar works must not be met by one work entered twice."""
    _, _, token = await company()
    async with client() as c:
        await c.post("/api/company/projects", headers=auth(token), json={
            "name": "Construction of C.C. road & drain at Pen", "client": "PWD Pen", "value_inr": 11800000, "completion_date": "2024-03-31", "category": "Roads and bridges"})
        answer["json"] = {"projects": [WORK]}
        await add(c, token, CERT, "cert.txt", "completion_cert", "work_experience")
        [p] = await waiting(c, token)
        r = (await c.post("/api/company/pending/confirm-all", headers=auth(token), json={"ids": [p["id"]]})).json()
        assert len((await vault(c, token))["projects"]) == 1
        assert r["confirmed"] == 0 and not p["sure"] and "1.18 Cr" in p["replaces"]
        assert (await c.post(f"/api/company/pending/{p['id']}/confirm", headers=auth(token), json={"fields": {}})).status_code == 200
        [w] = (await vault(c, token))["projects"]
        assert (w["name"], w["value_inr"], w["category"]) == (WORK["name"], 12000000, "Roads and bridges")


async def test_one_work_in_two_papers_is_confirmed_once_and_yearly_works_stay_apart(answer):
    _, _, token = await company()
    async with client() as c:
        answer["json"] = {"projects": [WORK]}
        await add(c, token, CERT, "cert.txt", "completion_cert", "work_experience")
        answer["json"] = {"projects": [{**WORK, "value_inr": 12500000}, {**WORK, "completion_date": "2023-03-30"},
                                       {**WORK, "client": "Zilla Parishad Alibag"}]}
        await add(c, token, CERT.replace("1,20,00,000", "1,25,00,000") + "30/03/2023 Rs. 1,20,00,000 Zilla Parishad Alibag", "list.txt",
                  "similar_work_summary", "work_experience")
        rows = await waiting(c, token)
        assert len(rows) == 4
        r = (await c.post("/api/company/pending/confirm-all", headers=auth(token), json={"ids": [p["id"] for p in rows]})).json()
        assert r == {"confirmed": 3, "waiting": 1}
        assert len((await vault(c, token))["projects"]) == 3
        [left] = await waiting(c, token)
        assert left["fields"]["value_inr"] == 12500000 and left["replaces"]


async def test_works_that_only_look_alike_are_two_works():
    from app.services.company_facts import same_work

    def work(name, value=5_000_000, client="Zilla Parishad Raigad", done="2024-03-31"):
        return {"category": "project", "key": name, "num": value, "payload": {"name": name, "client": client, "completion_date": done}}
    name = "Construction of CC road and drain at village {} taluka Pen district Raigad under ZP fund"
    a = work(name.format("Wadgaon"))
    for other in (work(name.format("Borli")), work(name.format("Wadgaon"), value=9_000_000), work(name.format("Wadgaon"), done="2023-03-31"),
                  work(name.format("Wadgaon"), client="CIDCO"), work("Road work")):
        assert not same_work(a, other) and not same_work(other, a)
    assert not same_work(work("Widening of road from km 0 to km 5"), work("Widening of road from km 5 to km 10"))
    assert not same_work(work("Building repairs package 1"), work("Building repairs package 2"))
    for other in (work("Const. of C.C. road & drain, Vadgaon"), work(name.format("Wadgaon"), client="Executive Engineer, ZP", done=None),
                  work(name.format("Wadgaon"), client="")):
        assert same_work(a, other) and same_work(other, a)


async def test_replacing_or_deleting_a_paper_keeps_the_details_another_paper_still_shows(answer):
    _, _, token = await company()
    text = "Turnover for the year 2024-25 was Rs. 3,98,10,000 as certified by us"
    answer["json"] = {"turnover_years": [{"year": 2025, "value_inr": 39810000}]}
    async with client() as c:
        first = await add(c, token, text, "blurred.txt", "ca_turnover_cert", "financial")
        second = await add(c, token, text + ".", "clear.txt", "ca_turnover_cert", "financial", replace=first["id"])
        [p] = await waiting(c, token)
        assert p["document_id"] == second["id"] and p["filename"] == "clear.txt"
        third = await add(c, token, text + "..", "copy.txt", "ca_turnover_cert", "financial")
        await c.delete(f"/api/company/documents/{second['id']}", headers=auth(token))
        [p] = await waiting(c, token)
        assert p["document_id"] == third["id"]
        await c.post(f"/api/company/pending/{p['id']}/reject", headers=auth(token))
        await c.delete(f"/api/company/documents/{third['id']}", headers=auth(token))
        assert await waiting(c, token) == []


def _png(im) -> bytes:
    out = io.BytesIO()
    im.save(out, "PNG", **({"transparency": 0} if im.mode == "P" else {}))
    return out.getvalue()


async def test_a_letterhead_that_is_no_picture_is_refused():
    _, _, token = await company()
    async with client() as c:
        r = await c.post("/api/company/letterhead/upload", headers=auth(token), files={"file": ("logo.png", b"this is not a picture", "image/png")},
                         data={"position": "header"})
        assert r.status_code == 422
        assert (await c.get("/api/company/letterhead", headers=auth(token))).json()["header_image_data_url"] is None


async def test_a_logo_with_a_clear_background_gets_no_black_box():
    from PIL import Image
    _, _, token = await company()
    logo = Image.new("P", (40, 20), 0)
    logo.putpalette([0, 0, 0, 200, 30, 30] + [0] * 762)
    logo.paste(1, (10, 5, 30, 15))
    async with client() as c:
        r = await c.post("/api/company/letterhead/upload", headers=auth(token), files={"file": ("logo.png", _png(logo), "image/png")}, data={"position": "header"})
    assert r.status_code == 200
    kept = Image.open(io.BytesIO(base64.b64decode(r.json()["data_url"].split(",", 1)[1]))).convert("RGBA")
    corner = Image.alpha_composite(Image.new("RGBA", kept.size, "white"), kept).getpixel((0, 0))
    assert min(corner[:3]) > 240


# ── People ──

async def test_a_suspended_own_company_does_not_lock_a_person_out_of_the_others():
    home, user_id, _ = await company()
    client_co, _, _ = await company(name="Client Infra")
    await join(user_id, client_co, "member")
    async with db_session() as db:
        await db.execute(update(Tenant).where(Tenant.id == home).values(is_active=False))
        await db.commit()
        assert await memberships.session_company(db, await db.get(User, user_id)) == (client_co, "member")


async def test_a_wrong_gstin_given_at_sign_up_is_not_saved():
    async with client() as c:
        for gstin, kept in (("27AAKFA4321M1ZX", None), ("27aakfa4321m1zd", "27AAKFA4321M1ZD")):
            r = await c.post("/api/auth/register", json={"email": f"s_{uuid.uuid4().hex[:10]}@example.in", "password": "Password123!",
                                                         "company_name": "Asha Infra", "gstin": gstin})
            assert r.status_code == 201
            assert (await vault(c, r.json()["access_token"]))["gstin"] == kept


async def test_waiting_as_long_as_told_ends_the_rate_limit(monkeypatch):
    """Tries that were refused must not count: the wait we name has to be the whole wait."""
    from app.core import rate_limiter
    clock = [1_800_000_000.0]
    monkeypatch.setattr(rate_limiter, "time", type("T", (), {"time": staticmethod(lambda: clock[0])}))
    monkeypatch.delitem(sys.modules, "pytest")
    monkeypatch.setattr(get_settings(), "app_env", "development")
    monkeypatch.setattr(rate_limiter, "_redis_client", None)
    key = f"aud2:{uuid.uuid4().hex}"
    for _ in range(3):
        assert (await rate_limiter.check_rate_limit(key, 3, 60))[0]
    for _ in range(20):  # someone keeps pressing the button
        clock[0] += 2
        ok, _, wait = await rate_limiter.check_rate_limit(key, 3, 60)
        assert not ok
    clock[0] += wait + 1
    allowed = (await rate_limiter.check_rate_limit(key, 3, 60))[0]
    assert rate_limiter._redis_client is not None
    await rate_limiter._redis_client.aclose()
    assert allowed


async def test_guesses_sent_together_use_up_a_code_and_two_presses_make_one_account():
    from app.services.email_service import get_email_service
    service, email = get_email_service(), f"code_{uuid.uuid4().hex[:8]}@example.in"
    await service.save_otp(email, "123456")
    await asyncio.gather(*(service.verify_otp(email, "000000") for _ in range(20)))
    assert not (await service.verify_otp(email, "123456"))[0]
    await service.save_otp(email, "123456")
    for wrong in range(3):
        assert "remaining" in (await service.verify_otp(email, "000000"))[1]
    async with client() as c:
        got = await asyncio.gather(*(c.post("/api/auth/otp/verify", json={"email": email, "otp": "123456"}) for _ in range(3)))
    assert sorted(r.status_code for r in got) in ([200, 400, 400],)
    async with db_session() as db:
        assert len((await db.execute(select(User).where(User.email == email))).scalars().all()) == 1


async def test_a_second_press_never_takes_the_code_from_the_right_last_try(monkeypatch):
    from app.services.email_service import get_email_service
    service, email = get_email_service(), f"code_{uuid.uuid4().hex[:8]}@example.in"
    await service.save_otp(email, "123456")
    for _ in range(3):
        await service.verify_otp(email, "000000")
    count, remove, last = service._kv_incr, service._kv_del, set()

    async def counted(key, ttl):
        n = await count(key, ttl)
        if n == 4:
            last.add(asyncio.current_task())
        return n

    async def removed(key):
        if asyncio.current_task() in last:  # the last try allowed is slow to reach Redis; the presses after it are not
            await asyncio.sleep(0.2)
        return await remove(key)
    monkeypatch.setattr(service, "_kv_incr", counted)
    monkeypatch.setattr(service, "_kv_del", removed)
    assert sorted(ok for ok, _ in await asyncio.gather(*(service.verify_otp(email, "123456") for _ in range(3)))) == [False, False, True]
    assert not (await service.verify_otp(email, "123456"))[0]


async def test_credits_moved_to_another_company_and_expired_there_are_not_taken_twice():
    tenant_id, user_id, token = await company()
    async with client() as c:
        other = uuid.UUID((await c.post("/api/workspaces", headers=auth(token), json={"name": "Second Co"})).json()["tenant_id"])
        _, old = await buy(c, tenant_id, user_id)
        r = await c.post("/api/workspaces/transfer", headers=auth(token), json={
            "from_tenant_id": str(tenant_id), "to_tenant_id": str(other), "credits": 200, "idempotency_key": uuid.uuid4().hex})
        assert r.status_code == 200
        async with db_session() as db:
            await db.execute(update(CreditLedgerEntry).where(CreditLedgerEntry.tenant_id == other).values(expires_at=datetime.utcnow() - timedelta(days=1)))
            await db.commit()
        await _expire_now(tenant_id, old)
        async with db_session() as db:
            await db.execute(update(Notification).where(Notification.tenant_id == other).values(created_at=datetime.utcnow() - timedelta(days=8)))
            await db.commit()
        from app.services.credit_expiry import run_credit_expiry
        await run_credit_expiry()
        assert (await wallet(tenant_id), await wallet(other)) == ((0, 0), (0, 0))
        await buy(c, tenant_id, user_id)
        await buy(c, other, user_id)
        await webhook(c, "refund.processed", refund=refund(old, 49900))
        assert (await wallet(tenant_id), await wallet(other)) == ((500, 500), (500, 500))


@pytest.mark.asyncio
async def test_a_guest_cannot_have_company_papers_read():
    """Reading a paper uses the AI; anyone could make guest sessions and send papers without end."""
    async with client() as c:
        guest = (await c.post("/api/auth/anonymous")).json()["access_token"]
        r = await c.post("/api/company/documents", headers={"Authorization": f"Bearer {guest}"}, files={"file": ("pan.pdf", b"%PDF-1.4", "application/pdf")})
    assert r.status_code == 401  # get_registered_user


def test_a_year_that_is_no_number_is_named_and_not_a_crash():
    from app.services import company_facts
    t = {"category": "financial", "key": "turnover_fy2024", "raw": "x", "num": 1.0, "payload": {"year": 2024, "value_inr": 1.0}}
    with pytest.raises(company_facts.NotReady, match="year"):
        company_facts._apply_edits(t, {"year": "2023-24"})
