"""Team roles, invites, several companies per person, credit transfers and the consultant's desk."""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.core.deadlines import now_india
from app.models import CompanyDocument, Instrument, Tenant, TenantInvite, Tender, User
from app.services import credits as credits_svc
from tests.platform_helpers import auth, client, company, db_session, join, wallet

pytestmark = pytest.mark.asyncio


def _code(r):
    return r.status_code, r.json()["detail"]["code"]


async def _tender(tenant_id, **kw) -> uuid.UUID:
    tid = uuid.uuid4()
    async with db_session() as db:
        db.add(Tender(id=tid, tenant_id=tenant_id, **{"title": "Road work", "status": "ready", **kw}))
        await db.commit()
    return tid


async def _invite(c, owner, email, role="member"):
    r = await c.post("/api/team/invites", json={"email": email, "role": role}, headers=auth(owner))
    assert r.status_code == 201, r.text
    return r.json(), r.json()["accept_url"].split("token=")[1]


# ── Roles ──

async def test_a_viewer_can_read_but_not_change_or_spend():
    tenant_id, _, _ = await company(credits=500, op="admin_grant")
    _, uid, _ = await company()
    viewer = await join(uid, tenant_id, "viewer")
    tid = await _tender(tenant_id)
    async with client() as c:
        assert (await c.get("/api/tenders", headers=auth(viewer))).status_code == 200
        for method, path, body in (
            ("PATCH", f"/api/tenders/{tid}", {"notes": "x"}), ("DELETE", f"/api/tenders/{tid}", None),
            ("POST", f"/api/rag/{tid}/query", {"question": "What is the EMD?"}), ("POST", f"/api/compliance/{tid}/check", {}),
            ("POST", "/api/instruments", {"kind": "emd", "mode": "dd", "amount_inr": 1}),
            ("POST", "/api/plans/razorpay/create-order", {"plan_id": "single"}),
            ("POST", "/api/team/invites", {"email": "a@b.in"}), ("PUT", "/api/company/vault", {}),
        ):
            assert _code(await c.request(method, path, json=body, headers=auth(viewer))) == (403, "role_forbidden"), path
        assert (await c.post("/api/notifications/read", json={"ids": []}, headers=auth(viewer))).status_code != 403
    async with db_session() as db:  # the second lock: the charge itself
        with pytest.raises(Exception) as e:
            await credits_svc.charge(db, tenant_id, uid, "read", tid)
    assert e.value.status_code == 403
    assert await wallet(tenant_id) == (500, 500)


async def test_a_member_works_and_spends_but_cannot_buy_invite_or_delete():
    tenant_id, _, _ = await company(credits=500, op="admin_grant")
    _, uid, _ = await company()
    member = await join(uid, tenant_id, "member")
    tid = await _tender(tenant_id)
    async with client() as c:
        assert (await c.patch(f"/api/tenders/{tid}", json={"notes": "x"}, headers=auth(member))).status_code == 200
        assert _code(await c.delete(f"/api/tenders/{tid}", headers=auth(member))) == (403, "role_forbidden")
        assert _code(await c.post("/api/plans/razorpay/create-order", json={"plan_id": "single"}, headers=auth(member))) == (403, "role_forbidden")
        assert _code(await c.post("/api/team/invites", json={"email": "a@b.in"}, headers=auth(member))) == (403, "role_forbidden")


async def test_a_company_admin_is_not_a_platform_admin():
    tenant_id, _, _ = await company()
    _, uid, _ = await company()
    admin = await join(uid, tenant_id, "admin")
    async with client() as c:
        assert (await c.get("/api/admin/metrics", headers=auth(admin))).status_code == 403
        me = (await c.get("/api/auth/me", headers=auth(admin))).json()
    assert (me["role"], me["workspace_role"], me["tenant_id"]) == ("owner", "admin", str(tenant_id))


async def test_people_delete_only_their_own_notes():
    tenant_id, _, owner = await company()
    _, uid, _ = await company()
    member = await join(uid, tenant_id, "member")
    tid = await _tender(tenant_id)
    async with client() as c:
        notes = [(await c.post(f"/api/tenders/{tid}/comments", json={"body": "hi"}, headers=auth(t))).json()["id"] for t in (owner, member)]
        assert _code(await c.delete(f"/api/tenders/{tid}/comments/{notes[0]}", headers=auth(member))) == (403, "role_forbidden")
        assert (await c.delete(f"/api/tenders/{tid}/comments/{notes[1]}", headers=auth(member))).status_code == 200


# ── Invites ──

async def test_invite_accept_assign_and_remove():
    tenant_id, _, owner = await company(name="Shree Buildcon")
    home, uid, guest = await company(email=(email := f"ravi_{uuid.uuid4().hex[:8]}@example.in"))
    tid = await _tender(tenant_id)
    async with client() as c:
        invite, token = await _invite(c, owner, email.upper())
        async with db_session() as db:
            row = await db.get(TenantInvite, uuid.UUID(invite["id"]))
            assert token not in row.token_hash and row.expires_at > datetime.utcnow() + timedelta(days=6, hours=23)
        preview = (await c.post("/api/team/invites/preview", json={"token": token}, headers=auth(guest))).json()
        assert (preview["company_name"], preview["role"]) == ("Shree Buildcon", "member")
        joined = (await c.post("/api/team/invites/accept", json={"token": token}, headers=auth(guest))).json()
        assert joined["tenant_id"] == str(tenant_id)
        inside = auth(joined["access_token"])
        assert [t["id"] for t in (await c.get("/api/tenders", headers=inside)).json()] == [str(tid)]
        assert _code(await c.post("/api/team/invites/accept", json={"token": token}, headers=auth(guest))) == (404, "invite_not_found")

        r = await c.patch(f"/api/tenders/{tid}/review", headers=auth(owner),
                          json={"review_status": "in_review", "assigned_to_user_id": str(uid)})
        assert r.status_code == 200
        names = {m["id"] for m in (await c.get(f"/api/tenders/{tid}/team", headers=auth(owner))).json()["members"]}
        assert str(uid) in names and len(names) == 2

        assert (await c.delete(f"/api/team/members/{uid}", headers=auth(owner))).status_code == 204
        assert _code(await c.get("/api/tenders", headers=inside)) == (401, "session_expired")
        assert (await c.get("/api/tenders", headers=auth(guest))).status_code == 200  # their own company is untouched
        assert (await c.get(f"/api/tenders/{tid}/team", headers=auth(owner))).json()["assigned_to_user_id"] is None


async def test_an_invite_is_for_one_email_and_can_be_resent_revoked_and_expire():
    _, _, owner = await company()
    _, _, right = await company(email=(email := f"right_{uuid.uuid4().hex[:8]}@example.in"))
    _, _, wrong = await company()
    async with client() as c:
        invite, first = await _invite(c, owner, email)
        assert _code(await c.post("/api/team/invites", json={"email": email}, headers=auth(owner))) == (409, "already_invited")
        assert _code(await c.post("/api/team/invites/accept", json={"token": first}, headers=auth(wrong))) == (403, "invite_other_email")
        again = (await c.post(f"/api/team/invites/{invite['id']}/resend", headers=auth(owner))).json()["accept_url"].split("token=")[1]
        assert _code(await c.post("/api/team/invites/preview", json={"token": first}, headers=auth(right))) == (404, "invite_not_found")
        async with db_session() as db:
            await db.execute(update(TenantInvite).where(TenantInvite.id == uuid.UUID(invite["id"]))
                             .values(expires_at=datetime.utcnow() - timedelta(minutes=1)))
            await db.commit()
        assert _code(await c.post("/api/team/invites/accept", json={"token": again}, headers=auth(right))) == (410, "invite_expired")
        again = (await c.post(f"/api/team/invites/{invite['id']}/resend", headers=auth(owner))).json()["accept_url"].split("token=")[1]
        assert (await c.delete(f"/api/team/invites/{invite['id']}", headers=auth(owner))).status_code == 204
        assert _code(await c.post("/api/team/invites/accept", json={"token": again}, headers=auth(right))) == (404, "invite_not_found")


async def test_the_owner_cannot_be_removed_or_demoted_and_other_companies_cannot_be_touched():
    tenant_id, owner_id, _ = await company()
    _, uid, stranger = await company()
    admin = await join(uid, tenant_id, "admin")
    async with client() as c:
        assert _code(await c.delete(f"/api/team/members/{owner_id}", headers=auth(admin))) == (409, "owner_protected")
        assert _code(await c.patch(f"/api/team/members/{owner_id}", json={"role": "viewer"}, headers=auth(admin))) == (409, "owner_protected")
        assert (await c.patch(f"/api/team/members/{owner_id}", json={"role": "owner"}, headers=auth(admin))).status_code == 422
        assert _code(await c.delete(f"/api/team/members/{owner_id}", headers=auth(stranger))) == (404, "member_not_found")


async def test_a_role_change_takes_effect_on_the_next_request():
    tenant_id, _, owner = await company()
    _, uid, _ = await company()
    member = await join(uid, tenant_id, "member")
    tid = await _tender(tenant_id)
    async with client() as c:
        assert (await c.patch(f"/api/team/members/{uid}", json={"role": "viewer"}, headers=auth(owner))).status_code == 200
        assert _code(await c.patch(f"/api/tenders/{tid}", json={"notes": "x"}, headers=auth(member))) == (403, "role_forbidden")


# ── Several companies ──

async def _add_company(c, token, name="Client One"):
    r = await c.post("/api/workspaces", json={"name": name}, headers=auth(token))
    assert r.status_code == 201, r.text
    return uuid.UUID(r.json()["tenant_id"])


async def _switch(c, token, tenant_id):
    return await c.post(f"/api/workspaces/{tenant_id}/switch", headers=auth(token))


async def test_client_companies_are_separate_and_closed_to_everyone_else():
    home, _, token = await company()
    other, _, stranger = await company()
    async with client() as c:
        client_id = await _add_company(c, token)
        there = (await _switch(c, token, client_id)).json()["access_token"]
        tid = await _tender(client_id)
        assert (await c.get(f"/api/tenders/{tid}", headers=auth(there))).status_code == 200
        assert (await c.get(f"/api/tenders/{tid}", headers=auth(token))).status_code == 404
        assert (await c.get(f"/api/tenders/{tid}", headers=auth(stranger))).status_code == 404
        assert _code(await _switch(c, stranger, client_id)) == (404, "company_not_found")
        assert _code(await _switch(c, token, other)) == (404, "company_not_found")
        listed = (await c.get("/api/workspaces", headers=auth(there))).json()
        assert [(w["tenant_id"], w["role"], w["is_current"]) for w in listed] == [(str(home), "owner", False), (str(client_id), "owner", True)]


async def test_a_new_company_brings_no_bonus_and_shares_the_free_read_and_imports():
    home, uid, token = await company()
    async with client() as c:
        second = await _add_company(c, token)
        there = (await _switch(c, token, second)).json()["access_token"]
        assert await wallet(second) == (0, 0)
        assert (await c.get("/api/plans/credits", headers=auth(there))).json()["daily_free_available"] is True
        t1, t2 = await _tender(home), await _tender(second)
        async with db_session() as db:
            assert (await credits_svc.charge(db, second, uid, "read", t2)).daily_pass_used is True
            await db.commit()
            with pytest.raises(Exception) as e:
                await credits_svc.charge(db, home, uid, "read", t1)
        assert e.value.detail["code"] == "insufficient_credits"
        assert (await c.get("/api/plans/credits", headers=auth(token))).json()["daily_free_available"] is False
    async with db_session() as db:
        for tenant_id in (home, second, home):
            await credits_svc.reserve_trial_import(db, tenant_id, None, f"IRN-{uuid.uuid4().hex[:8]}")
        await db.commit()
        for tenant_id in (home, second):
            with pytest.raises(Exception) as e:
                await credits_svc.require_import_allowance(db, tenant_id)
            assert e.value.detail["code"] == "import_trial_used"


async def test_sign_in_opens_the_company_used_last_until_access_ends():
    from app.services.memberships import session_company
    home, uid, token = await company()
    async with client() as c:
        second = await _add_company(c, token)
        await _switch(c, token, second)
    async with db_session() as db:
        assert (await session_company(db, await db.get(User, uid)))[0] == second
        await db.execute(update(Tenant).where(Tenant.id == second).values(is_active=False))
        await db.commit()
    async with db_session() as db:
        assert (await session_company(db, await db.get(User, uid)))[0] == home


# ── Credit transfers ──

async def _transfer(c, token, a, b, n, key=None):
    return await c.post("/api/workspaces/transfer", headers=auth(token), json={
        "from_tenant_id": str(a), "to_tenant_id": str(b), "credits": n, "idempotency_key": key or uuid.uuid4().hex})


async def test_bought_credits_move_once_keep_their_expiry_and_welcome_credits_stay():
    home, uid, token = await company(credits=25)
    from app.models import CreditLedgerEntry
    ends = datetime.utcnow() + timedelta(days=100)
    async with db_session() as db:
        db.add(CreditLedgerEntry(tenant_id=home, operation_type="razorpay_purchase", credits_delta=100, expires_at=ends,
                                 idempotency_key=f"rzp-{uuid.uuid4().hex}"))
        await db.execute(update(Tenant).where(Tenant.id == home).values(credit_balance=125))
        await db.commit()
    async with client() as c:
        second = await _add_company(c, token)
        r = await _transfer(c, token, home, second, 101)
        assert _code(r) == (409, "insufficient_balance") and r.json()["detail"]["available"] == 100
        key = uuid.uuid4().hex
        both = await asyncio.gather(_transfer(c, token, home, second, 60, key), _transfer(c, token, home, second, 60, key))
        assert [r.status_code for r in both] == [200, 200]
        assert _code(await _transfer(c, token, home, second, 61, key)) == (409, "idempotency_key_reused")
    assert (await wallet(home), await wallet(second)) == ((65, 65), (60, 60))
    async with db_session() as db:
        assert [(x.remaining, x.expires_at) for x in await credits_svc.open_lots(db, second)] == [(60, ends)]


async def test_only_the_owner_of_both_companies_can_move_credits():
    a, _, _ = await company(credits=100, op="admin_grant")
    b, uid, token = await company()
    await join(uid, a, "admin")
    async with client() as c:
        assert _code(await _transfer(c, token, a, b, 10)) == (403, "role_forbidden")
        assert _code(await _transfer(c, token, b, a, 10)) == (403, "role_forbidden")
    assert (await wallet(a), await wallet(b)) == ((100, 100), (0, 0))


# ── Desk ──

async def test_the_desk_shows_each_company_and_only_paid_verdicts():
    home, uid, token = await company(credits=100, op="admin_grant")
    foreign, _, _ = await company()
    soon, later = now_india() + timedelta(days=5), now_india() + timedelta(days=30)
    async with client() as c:
        second = await _add_company(c, token)
        paid = await _tender(home, closing_at=soon, summary_jsonb={"eligibility_verdict": "ELIGIBLE"})
        await _tender(home, closing_at=later, summary_jsonb={"eligibility_verdict": "NOT_ELIGIBLE"})
        lost = await _tender(second, bid_stage="lost")
        await _tender(foreign, closing_at=soon)
        async with db_session() as db:
            await credits_svc.charge(db, home, uid, "eligibility", paid)
            db.add(Instrument(tenant_id=second, tender_id=lost, kind="emd", mode="dd", amount_inr=50000, status="active"))
            db.add(CompanyDocument(id=uuid.uuid4(), tenant_id=second, category="tax", doc_type="gst", filename="GST.pdf",
                                   expiry_date=datetime.utcnow() + timedelta(days=10)))
            await db.commit()
        d = (await c.get("/api/workspaces/desk", headers=auth(token))).json()
    assert d["totals"] == {"companies": 2, "open_tenders": 2, "deadlines_14d": 1, "expiring_documents": 1, "emd_stuck_inr": 50000.0}
    mine, theirs = d["companies"]
    assert (mine["tenant_id"], theirs["tenant_id"]) == (str(home), str(second))
    assert [(v["tender_id"], v["verdict"]) for v in mine["verdicts"]] == [(str(paid), "ELIGIBLE")]
    assert [x["tender_id"] for x in mine["deadlines"]] == [str(paid)]
    assert theirs["expiring_documents"][0]["name"] == "GST.pdf"
    assert theirs["emd_stuck"]["items"][0]["next_letter"] == "first_request"
