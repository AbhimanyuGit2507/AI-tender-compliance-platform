"""Settings > Your data and Delete your account: what goes, what stays, and who is asked. Real local Postgres."""
from __future__ import annotations

import io
import json
import uuid
import zipfile
from datetime import datetime, timedelta

import pytest
from sqlalchemy import delete, select

from app.core.database import Base
from app.core.security import create_access_token, hash_password
from app.models import (
    AuditLog,
    BOQItem,
    ClosedAccount,
    CompanyDocument,
    CompanyFact,
    ConsentEvent,
    CreditLedgerEntry,
    EmailLog,
    Job,
    ParsedArtifact,
    PaymentOrder,
    SavedSearch,
    Tenant,
    TenantMembership,
    Tender,
    TenderComment,
    TenderDocument,
    TenderRequirement,
    User,
)
from app.services import account_close, account_export
from app.services.email_service import get_email_service
from app.services.storage import get_storage_backend
from tests.platform_helpers import auth, client, company, db_session, join, wallet

pytestmark = pytest.mark.asyncio


async def _filled(tenant_id, user_id, name: str = "asha") -> dict:
    """A company with a tender, a paper, files, results and a paid order."""
    tender_id, doc_id, req_id, sha = uuid.uuid4(), uuid.uuid4(), uuid.uuid4(), uuid.uuid4().hex * 2
    keys = {"tender": f"{tenant_id}/{tender_id}/a_nit.pdf", "pages": f"{tenant_id}/{tender_id}/a_nit.pdf.pagetext.json",
            "paper": f"{tenant_id}/{uuid.uuid4()}/b_pan.pdf", "guest": f"{uuid.uuid4()}/{tender_id}/c_guest.pdf"}
    for key in keys.values():
        await get_storage_backend().put(key, f"file {name}".encode())
    async with db_session() as db:
        db.add(Tender(id=tender_id, tenant_id=tenant_id, title="Road: km 1/4 <repair>", status="ready", assigned_to_user_id=user_id,
                      summary_jsonb={"overview": "secret until paid"}))
        await db.flush()
        for key in ("tender", "guest"):
            db.add(TenderDocument(id=doc_id if key == "tender" else uuid.uuid4(), tenant_id=tenant_id, tender_id=tender_id, file_sha256=sha, filename="nit.pdf",
                                  doc_category="nit", storage_key=keys[key], processing_status="done"))
        db.add(TenderRequirement(id=req_id, tenant_id=tenant_id, tender_id=tender_id, category="financial", title="Turnover", exact_snippet="x"))
        db.add(BOQItem(tenant_id=tenant_id, tender_id=tender_id, item_no="1", description="=Earthwork"))
        db.add(ParsedArtifact(file_sha256=sha, mime_type="application/pdf"))
        db.add(CompanyDocument(tenant_id=tenant_id, category="kyc", doc_type="pan", filename="pan.pdf", storage_key=keys["paper"], extracted_text="ABCDE1234F"))
        db.add(CompanyFact(tenant_id=tenant_id, fact_category="identity", fact_key="pan", raw_value="=ABCDE1234F", verification_status="verified"))
        db.add(SavedSearch(tenant_id=tenant_id, user_id=user_id, name="Roads"))
        db.add(TenderComment(tenant_id=tenant_id, tender_id=tender_id, user_id=user_id, author_name="Asha", body="Call the office"))
        db.add(ConsentEvent(user_id=user_id, address="x", purpose="tips", channel="email", granted=True, source="signup"))
        db.add(PaymentOrder(tenant_id=tenant_id, user_id=user_id, plan_id="p", plan_name="Pack", order_id=f"o_{uuid.uuid4().hex}", receipt="r",
                            amount_paise=19900, amount_inr=199, credits_to_grant=100, status="paid", paid_at=datetime.utcnow()))
        db.add(PaymentOrder(tenant_id=tenant_id, user_id=user_id, plan_id="p", plan_name="Pack", order_id=f"o_{uuid.uuid4().hex}", receipt="r",
                            amount_paise=19900, amount_inr=199, credits_to_grant=100, status="created", buyer_company="Asha Infra", buyer_gstin="07X"))
        await db.commit()
    return {"tender_id": tender_id, "sha": sha, "keys": keys}


async def _password(user_id, password: str = "right-one-1") -> str:
    async with db_session() as db:
        u = await db.get(User, user_id)
        u.password_hash = hash_password(password)
        await db.commit()
        return u.email


async def _left(tenant_id) -> set[str]:
    """Tables that still have a row of this company."""
    out = set()
    async with db_session() as db:
        for table in Base.metadata.sorted_tables:
            if "tenant_id" in table.c and (await db.execute(select(table.c.tenant_id).where(table.c.tenant_id == tenant_id).limit(1))).first():
                out.add(table.name)
    return out


async def _stored(key: str) -> bool:
    try:
        return bool(await get_storage_backend().get(key))
    except FileNotFoundError:
        return False


async def _remove_files(tenant_id) -> None:
    async with db_session() as db:
        payload = (await db.execute(select(Job.payload).where(Job.kind == account_close.KIND_REMOVE_FILES,
                                                              Job.payload["folders"].contains([f"{tenant_id}/"])))).scalar_one()
    await account_close.remove_files(payload)
    await account_close.remove_files(payload)  # a second run finds nothing and does not fail


async def test_closing_removes_the_company_and_keeps_only_the_books():
    tenant_id, user_id, token = await company(credits=40)
    made = await _filled(tenant_id, user_id)
    email = await _password(user_id)
    async with client() as c:
        before = (await c.get("/api/account/closing", headers=auth(token))).json()
        assert before["companies"] == [{"name": "Asha Infra", "credits": 40, "tenders": 1, "papers": 1, "other_people": 0, "pass_until": None}]
        assert before["has_password"] and before["blocked"] is None and before["email"] == email
        r = await c.post("/api/account/close", json={"password": "right-one-1"}, headers=auth(token))
        assert r.status_code == 200, r.text
        assert (await c.get("/api/auth/me", headers=auth(token))).status_code == 401

    assert await _left(tenant_id) == {"credit_ledger_and_ai_runs", "payment_orders"}
    assert await wallet(tenant_id) == (0, 0)
    await _remove_files(tenant_id)
    assert not any([await _stored(k) for k in made["keys"].values()])
    async with db_session() as db:
        assert await db.get(User, user_id) is None
        tenant = await db.get(Tenant, tenant_id)
        assert (tenant.name, tenant.is_active) == ("Closed account", False)
        orders = {o.status: o for o in (await db.execute(select(PaymentOrder).where(PaymentOrder.tenant_id == tenant_id))).scalars()}
        assert orders["paid"].buyer_company == "Asha Infra" and orders["paid"].user_id is None  # the invoice still names its buyer
        assert orders["created"].buyer_company is None and orders["created"].buyer_gstin is None
        assert await db.get(ParsedArtifact, made["sha"]) is None
        for model, column in ((EmailLog, EmailLog.recipient_email), (AuditLog, AuditLog.details_jsonb["email"].astext)):
            assert (await db.execute(select(model).where(column == email))).first() is None
        assert (await db.execute(select(ConsentEvent).where(ConsentEvent.user_id == user_id))).first() is None


async def test_a_company_without_entries_in_the_books_is_gone_completely():
    tenant_id, user_id, token = await company()
    await _password(user_id)
    async with client() as c:
        assert (await c.post("/api/account/close", json={"password": "right-one-1"}, headers=auth(token))).status_code == 200
    async with db_session() as db:
        assert await db.get(Tenant, tenant_id) is None


async def test_a_signed_in_browser_is_not_enough():
    tenant_id, user_id, token = await company()
    await _password(user_id)
    async with client() as c:
        for body in ({}, {"password": "wrong"}, {"otp": "000000"}):
            r = await c.post("/api/account/close", json=body, headers=auth(token))
            assert r.status_code == 400 and r.json()["detail"]["code"] in ("wrong_password", "wrong_code")
        assert (await c.post("/api/account/close", json={"password": "right-one-1"})).status_code == 401
    async with db_session() as db:
        assert await db.get(User, user_id) is not None


async def test_closing_with_a_code_and_not_with_a_sign_in_code():
    _, user_id, token = await company()
    async with db_session() as db:
        email = (await db.get(User, user_id)).email
    service = get_email_service()
    await service.save_otp(email, "111111", purpose="login")
    async with client() as c:
        assert (await c.post("/api/account/close", json={"otp": "111111"}, headers=auth(token))).status_code == 400
        assert (await c.post("/api/account/close/code", headers=auth(token))).json()["email"] == email
        await service.save_otp(email, "222222", purpose="close")
        assert (await c.post("/api/account/close", json={"otp": "222222"}, headers=auth(token))).status_code == 200


async def test_colleagues_keep_their_account_and_other_companies_are_untouched():
    mine, owner, token = await company(name="Mine")
    theirs, boss, _ = await company(name="Theirs", credits=10)
    made = await _filled(theirs, boss, "boss")
    await join(owner, theirs, "member")
    async with db_session() as db:  # a colleague whose only company is this one
        helper = User(id=uuid.uuid4(), tenant_id=mine, role="member", email=f"h_{uuid.uuid4().hex[:8]}@example.in", email_verified=True, display_name="Hari")
        db.add(helper)
        db.add(TenderComment(tenant_id=theirs, tender_id=made["tender_id"], user_id=owner, author_name="Asha", body="Seen"))
        # The same notice at both companies: what was read from it stays for the other one.
        mine_tender = Tender(id=uuid.uuid4(), tenant_id=mine, title="T", status="ready")
        db.add(mine_tender)
        await db.flush()
        db.add(TenderDocument(tenant_id=mine, tender_id=mine_tender.id, file_sha256=made["sha"], filename="n.pdf", doc_category="nit", storage_key=made["keys"]["tender"]))
        await db.commit()
    await _password(owner)
    async with client() as c:
        before = (await c.get("/api/account/closing", headers=auth(token))).json()
        assert before["companies"][0]["other_people"] == 1 and before["other_companies"] == 1
        assert (await c.post("/api/account/close", json={"password": "right-one-1"}, headers=auth(token))).status_code == 200
    await _remove_files(mine)
    assert await _stored(made["keys"]["tender"]) and await wallet(theirs) == (10, 10)
    async with db_session() as db:
        hari = await db.get(User, helper.id)
        assert hari is not None and hari.tenant_id not in (mine, theirs)
        note = (await db.execute(select(TenderComment).where(TenderComment.body == "Seen", TenderComment.tenant_id == theirs))).scalar_one()
        assert (note.author_name, note.user_id) == ("Former member", None)
        assert await db.get(ParsedArtifact, made["sha"]) is not None
        assert (await db.execute(select(TenantMembership).where(TenantMembership.tenant_id == theirs, TenantMembership.user_id == owner))).first() is None


async def test_a_viewer_may_delete_their_own_account():
    theirs, _, _ = await company(name="Theirs")
    _, viewer, _ = await company(name="Own")
    await _password(viewer)
    token = await join(viewer, theirs, "viewer")
    async with client() as c:
        assert (await c.post("/api/account/close", json={"password": "right-one-1"}, headers=auth(token))).status_code == 200
    async with db_session() as db:
        assert (await db.get(Tenant, theirs)).is_active


async def test_the_platform_admin_and_an_owner_of_a_suspended_company_are_sent_to_support():
    _, admin, admin_token = await company(role="superadmin")
    await _password(admin)
    _, owner, token = await company()
    await _password(owner)
    async with db_session() as db:
        second = Tenant(id=uuid.uuid4(), name="Stopped Infra", is_active=False)
        db.add(second)
        await db.flush()
        db.add(TenantMembership(user_id=owner, tenant_id=second.id, role="owner"))
        await db.commit()
    async with client() as c:
        for t, code in ((admin_token, "platform_admin"), (token, "company_suspended")):
            assert (await c.get("/api/account/closing", headers=auth(t))).json()["blocked"]["code"] == code
            r = await c.post("/api/account/close", json={"password": "right-one-1"}, headers=auth(t))
            assert r.status_code == 409 and r.json()["detail"]["code"] == code
    async with db_session() as db:
        assert await db.get(User, owner) is not None


async def test_welcome_credits_are_given_once_to_an_address():
    from app.services import credits

    _, user_id, token = await company()
    email = await _password(user_id)
    async with client() as c:
        await c.post("/api/account/close", json={"password": "right-one-1"}, headers=auth(token))
    again, person, _ = await company(email=email.upper(), verified=False)
    async with db_session() as db:
        assert await credits.welcome_credits_waiting(db, person, again) == 0
        assert not await credits.grant_signup_bonus(db, again)
        row = await db.get(ClosedAccount, account_close.email_code(email))
        assert email not in row.email_hash
        row.closed_at = datetime.utcnow() - timedelta(days=400)
        await db.flush()
        await account_close.forget_old_codes(db)
        assert await credits.grant_signup_bonus(db, again)  # a year later it is a new customer


async def _zip(token: str) -> zipfile.ZipFile:
    async with client() as c:
        r = await c.get("/api/account/export", headers=auth(token))
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip" and ".zip" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    assert z.testzip() is None
    return z


async def test_the_export_has_records_and_files_but_no_secrets_or_unpaid_results():
    from openpyxl import load_workbook

    tenant_id, user_id, token = await company(credits=40, name="Asha / Infra: Pvt. Ltd.")
    made = await _filled(tenant_id, user_id)
    await _password(user_id)
    z = await _zip(token)
    root = "Asha _ Infra_ Pvt  Ltd"
    names = z.namelist()
    assert {"README.txt", "you.json", f"{root}/summary.xlsx", f"{root}/files/company papers/pan.pdf", f"{root}/data/credits.json"} <= set(names)
    assert sum(n.endswith("nit.pdf") or n.endswith("nit (2).pdf") for n in names) == 2
    assert not [n for n in names if ".." in n or n.startswith("/")]
    you = json.loads(z.read("you.json"))
    assert you["companies"] == [{"company": "Asha / Infra: Pvt. Ltd.", "role": "owner"}] and you["your_notes_on_tenders"][0]["note"] == "Call the office"
    everything = b"".join(z.read(n) for n in names if n.endswith((".json", ".txt")))
    for secret in (b"$2", b"password", b"storage_key", b"secret until paid", b"seed:"):
        assert secret not in everything, secret
    assert json.loads(z.read(f"{root}/data/tender_requirements.json")) == []  # the read was not bought
    assert json.loads(z.read(f"{root}/data/company_facts.json"))[0]["raw_value"] == "=ABCDE1234F"
    book = load_workbook(io.BytesIO(z.read(f"{root}/summary.xlsx")))
    cell = book["Company details"]["C2"]
    assert (cell.value, cell.data_type) == ("=ABCDE1234F", "s")
    assert book["Payments"].max_row == 3

    async with db_session() as db:
        db.add(CreditLedgerEntry(tenant_id=tenant_id, tender_id=made["tender_id"], operation_type="stage1_screening", credits_delta=0,
                                 idempotency_key=f"debit:{tenant_id}:{made['tender_id']}:stage1_screening"))
        await db.commit()
    z = await _zip(token)
    assert json.loads(z.read(f"{root}/data/tender_requirements.json"))[0]["title"] == "Turnover"
    assert b"secret until paid" in z.read(f"{root}/data/tenders.json")


async def test_a_member_gets_only_their_own_part():
    theirs, boss, _ = await company(name="Theirs")
    await _filled(theirs, boss)
    _, member, _ = await company(name="Own")
    z = await _zip(await join(member, theirs, "member"))
    assert {n.split("/")[0] for n in z.namelist()} == {"README.txt", "you.json", "Own"}


async def test_a_lost_file_is_named_and_the_rest_arrives():
    tenant_id, user_id, token = await company()
    made = await _filled(tenant_id, user_id)
    await get_storage_backend().delete(made["keys"]["paper"])
    z = await _zip(token)
    assert "pan.pdf" in z.read("MISSING.txt").decode() and any(n.endswith("nit.pdf") for n in z.namelist())


async def test_every_table_of_a_company_is_exported_or_left_out_on_purpose():
    """A table added later has to be decided on here."""
    left_out = {"users", "tenant_memberships",              # in people.json
                "knowledge_chunks", "text_translations",    # made from the files, for searching and reading
                "llm_calls", "alert_uses", "campaign_members", "payment_reversals", "email_logs", "whatsapp_logs"}  # our own bookkeeping
    tables = {t.name for t in Base.metadata.sorted_tables if "tenant_id" in t.c}
    assert tables == set(account_export.TABLES) | left_out


async def test_guests_have_no_account_to_delete():
    tenant_id, user_id = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=tenant_id, name="Guest"))
        await db.flush()
        db.add(User(id=user_id, tenant_id=tenant_id, is_anonymous=True))
        await db.commit()
    token = create_access_token(user_id, tenant_id, "owner", is_anonymous=True)
    async with client() as c:
        assert (await c.post("/api/account/close", json={"password": "x"}, headers=auth(token))).status_code == 401
    async with db_session() as db:
        await db.execute(delete(Tenant).where(Tenant.id == tenant_id))
        await db.commit()
