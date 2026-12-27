"""Faults found in the end-to-end audit of 27 Dec 2026: company papers, company forms, sign-up and payments."""
from __future__ import annotations

import asyncio
import io
import json
import uuid
from datetime import datetime, timedelta

import pymupdf
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.core.config import get_settings
from app.core.database import db_session
from app.core.security import create_access_token, hash_password
from app.main import app
from app.models import CompanyDocument, CompanyFact, PaymentOrder, Tenant, User
from app.services import company_papers, jobs, open_orders
from app.services.llm_router import LLMResponse, LLMRouter

pytestmark = pytest.mark.asyncio


@pytest.fixture
def answer(monkeypatch):
    box = {"json": {}}

    async def complete(self, tier, messages, **kw):
        if "raise" in box:
            raise RuntimeError("no provider")
        return LLMResponse(content=json.dumps(box["json"]), model_id="fake", tier=tier, input_tokens=1, output_tokens=1, latency_ms=1, cost_inr=0.0)

    async def ocr(self, *a, **k):
        box["vision"] = box.get("vision", 0) + 1
        return box.get("seen", "")

    monkeypatch.setattr(LLMRouter, "complete", complete)
    monkeypatch.setattr(LLMRouter, "ocr_page", ocr)
    return box


async def account(role="owner", **tenant):
    t, u = uuid.uuid4(), uuid.uuid4()
    async with db_session() as db:
        db.add(Tenant(id=t, name=tenant.pop("name", "Asha Constructions"), credit_balance=0, **tenant))
        await db.flush()
        db.add(User(id=u, tenant_id=t, role=role, email=f"a_{uuid.uuid4().hex[:8]}@example.in", email_verified=True,
                    password_hash=hash_password("Password123!")))
        await db.commit()
    return t, {"Authorization": f"Bearer {create_access_token(u, t, role)}"}


def client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://t")


async def add(c, h, content, name="paper.txt", doc_type="auto", category="other", **data):
    return await c.post("/api/company/documents", headers=h, files={"file": (name, content if isinstance(content, bytes) else content.encode())},
                        data={"doc_type": doc_type, "category": category, **data})


def scan(text: str) -> bytes:
    """A PDF that is only a picture of the text."""
    a = pymupdf.open()
    a.new_page().insert_text((60, 80), text, fontsize=13, lineheight=1.6)
    png = a[0].get_pixmap(dpi=170, colorspace=pymupdf.csGRAY).tobytes("png")
    b = pymupdf.open()
    page = b.new_page()
    page.insert_image(page.rect, stream=png)
    return b.tobytes()


GST = ("Form GST REG-06\nRegistration Certificate\nRegistration Number : 27AAKFA4321M1ZD\nLegal Name ASHA CONSTRUCTIONS\n"
       "Constitution of Business  Partnership\nAddress Plot 12, MIDC Road, Pen, Raigad, Maharashtra, 402107\n")
TURNOVER = ("R K DESHMUKH AND CO\nChartered Accountants\nTURNOVER CERTIFICATE\nThis is to certify that the turnover of Asha Constructions\n"
            "as per the audited books of account is as under\nFinancial Year 2023-24   Rs. 3,12,45,000\nFinancial Year 2024-25   Rs. 3,98,10,000\n")


# ── Papers ──

async def test_papers_are_sorted_by_what_they_say_not_by_what_they_mention():
    kind = company_papers.kind_of
    assert kind(GST) == "gst_cert" and kind(TURNOVER) == "ca_turnover_cert"
    assert kind("PUBLIC WORKS DEPARTMENT\nWORK COMPLETION CERTIFICATE\nWork order date 10/11/2023, GSTIN 27AAKFA4321M1ZD") == "completion_cert"
    assert kind("Letter of Acceptance\nYour PAN AAKFA4321M and turnover certificate were checked") == "work_order"
    assert kind("INCOME TAX DEPARTMENT GOVT. OF INDIA\nPermanent Account Number Card\nAAKFA4321M") == "pan_card"
    assert kind("to whom it may concern") is None
    assert kind("", "Solvency-Certificate_2026.pdf") == "solvency_cert"


async def test_a_sorted_paper_never_counts_before_the_user_says_so(answer):
    answer["json"] = {"address": "Plot 12, MIDC Road, Pen, Raigad, Maharashtra, 402107", "signatory_name": "Asha Constructions"}
    _, h = await account()
    async with client() as c:
        r = (await add(c, h, GST, "one.txt")).json()
        assert (r["doc_type"], r["category"]) == ("gst_cert", "registration_identity")
        assert (await c.get("/api/company/vault", headers=h)).json()["gstin"] is None
        rows = {p["key"]: p for p in (await c.get("/api/company/pending", headers=h)).json()}
        assert rows["gstin"]["fields"]["number"] == "27AAKFA4321M1ZD"
        assert rows["pan"]["fields"]["number"] == "AAKFA4321M"  # inside the GSTIN
        assert rows["location"]["label"] == "Registered address" and rows["business_type"]["fields"]["number"] == "Partnership firm"
        done = await c.post("/api/company/pending/confirm-all", headers=h, json={"ids": [p["id"] for p in rows.values()]})
        assert done.json()["waiting"] == 0
        v = (await c.get("/api/company/vault", headers=h)).json()
        assert (v["gstin"], v["pan"], v["business_type"]) == ("27AAKFA4321M1ZD", "AAKFA4321M", "Partnership firm")
        # the same folder dropped again costs nothing and adds nothing
        again = (await add(c, h, GST, "one.txt")).json()
        assert again["id"] == r["id"] and again["already_added"]


async def test_one_yes_leaves_out_what_needs_a_closer_look(answer):
    _, h = await account()
    async with client() as c:
        await c.put("/api/company/vault", headers=h, json={"net_worth": 80000000})
        answer["json"] = {"net_worth_inr": 30000000, "turnover_years": [{"year": 2025, "value_inr": 39810000}]}
        await add(c, h, "Net worth Rs. 3,00,00,000 and turnover 2024-25 Rs. 3,98,10,000 as certified", "a.txt", "net_worth_cert", "financial")
        answer["json"] = {"turnover_years": [{"year": 2025, "value_inr": 41000000}, {"year": 2024, "value_inr": 31245000}]}
        await add(c, h, "Turnover 2024-25 Rs. 4,10,00,000 and 2023-24 Rs. 3,12,45,000 as certified", "b.txt", "ca_turnover_cert", "financial")
        rows = (await c.get("/api/company/pending", headers=h)).json()
        assert [p["fields"]["year"] for p in rows if p["sure"]] == [2024]
        r = (await c.post("/api/company/pending/confirm-all", headers=h, json={"ids": [p["id"] for p in rows]})).json()
        assert r == {"confirmed": 1, "waiting": 3}
        assert (await c.get("/api/company/vault", headers=h)).json()["net_worth"] == 80000000


async def test_a_scanned_paper_is_read_from_its_picture(answer):
    answer["json"] = {"turnover_years": [{"year": 2024, "value_inr": 31245000}, {"year": 2025, "value_inr": 39810000}]}
    tenant, h = await account()
    async with client() as c:
        r = await add(c, h, scan(TURNOVER), "scan0001.pdf")
        assert r.status_code == 201 and r.json()["analysis_status"] == "processing"
        await jobs.drain()
        [d] = (await c.get("/api/company/documents", headers=h)).json()
        assert (d["analysis_status"], d["doc_type"], d["category"]) == ("analyzed", "ca_turnover_cert", "financial")
        rows = (await c.get("/api/company/pending", headers=h)).json()
        assert sorted(p["fields"]["value_inr"] for p in rows) == [31245000, 39810000]
    assert "vision" not in answer  # clear enough for the free reader


async def test_a_paper_deleted_while_it_is_read_leaves_nothing(answer):
    tenant, h = await account()
    async with client() as c:
        d = (await add(c, h, TURNOVER, "t.txt", later="true")).json()
        assert (await c.delete(f"/api/company/documents/{d['id']}", headers=h)).status_code == 200
        await jobs.drain()
        assert (await c.get("/api/company/pending", headers=h)).json() == []


async def test_a_file_that_could_not_be_kept_is_not_a_success(answer, monkeypatch):
    class Broken:
        async def put(self, *a, **k):
            raise OSError("disk full")
    monkeypatch.setattr("app.api.company.get_storage_backend", lambda: Broken())
    _, h = await account()
    async with client() as c:
        r = await add(c, h, GST)
        assert r.status_code == 503 and "Nothing was added" in r.json()["detail"]
        assert (await c.get("/api/company/documents", headers=h)).json() == []


async def test_unreadable_empty_and_tender_files_are_named_as_such(answer):
    _, h = await account()
    async with client() as c:
        assert (await add(c, h, b"")).status_code == 422
        junk = (await add(c, h, b"%PDF-1.4 broken", "x.pdf")).json()
        assert junk["analysis_status"] == "failed"
        nit = ("NOTICE INVITING TENDER\nName of work: Road at Pen\nEarnest money Rs. 90,000\nEstimated cost Rs. 45,00,000\n"
               "Bidders shall submit the technical bid and the price bid online. Similar works. Bid validity 90 days.")
        t = (await add(c, h, nit, "nit.txt")).json()
        assert t["analysis_status"] == "tender" and t["to_confirm"] == 0


async def test_replacing_a_paper_is_one_step(answer):
    _, h = await account()
    async with client() as c:
        a = (await add(c, h, GST, "a.txt", "gst_cert", "registration_identity")).json()
        b = (await add(c, h, GST + "\nrenewed", "b.txt", "gst_cert", "registration_identity", replace=a["id"])).json()
        assert [d["id"] for d in (await c.get("/api/company/documents", headers=h)).json()] == [b["id"]]
        _, other = await account()
        assert (await add(c, other, GST, "c.txt", "gst_cert", replace=b["id"])).status_code == 404


async def test_a_paper_can_be_put_under_another_heading(answer):
    _, h = await account()
    async with client() as c:
        d = (await add(c, h, "to whom it may concern, regards and thanks from the office", "z.txt")).json()
        assert d["doc_type"] == "custom"
        r = await c.patch(f"/api/company/documents/{d['id']}", headers=h, json={"doc_type": "work_order"})
        assert r.json()["category"] == "work_experience"
        assert (await c.patch(f"/api/company/documents/{d['id']}", headers=h, json={"doc_type": "nonsense"})).status_code == 422


async def test_the_bank_managers_name_is_not_our_signatory(answer):
    answer["json"] = {"signatory_name": "Branch Manager", "solvency_inr": 15000000, "solvency_issued_on": "2026-10-05"}
    _, h = await account()
    async with client() as c:
        await add(c, h, "SOLVENCY CERTIFICATE dated 05/10/2026 good up to Rs. 1,50,00,000 Branch Manager", "s.txt")
        assert [p["key"] for p in (await c.get("/api/company/pending", headers=h)).json()] == ["solvency_inr"]


# ── Company forms ──

async def test_a_long_name_of_work_is_kept_in_full():
    name = "Construction of major bridge " + "with approaches " * 12
    _, h = await account()
    async with client() as c:
        r = await c.post("/api/company/projects", headers=h, json={"name": name, "client": "PWD", "value_inr": 4500000})
        assert r.status_code == 201
        assert (await c.post("/api/company/certificates", headers=h, json={"name": name})).status_code == 201
        assert (await c.get("/api/company/vault", headers=h)).json()["projects"][0]["name"] == name.strip()


async def test_editing_a_work_never_counts_it_twice():
    tenant, h = await account(role="member")
    body = {"name": "Road A", "client": "PWD", "value_inr": 4000000}
    async with client() as c:
        pid = (await c.post("/api/company/projects", headers=h, json=body)).json()["id"]
        assert (await c.put(f"/api/company/projects/{pid}", headers=h, json={**body, "value_inr": 4500000})).status_code == 200
        assert [p["value_inr"] for p in (await c.get("/api/company/vault", headers=h)).json()["projects"]] == [4500000]
        _, other = await account()
        assert (await c.put(f"/api/company/projects/{pid}", headers=other, json=body)).status_code == 404


async def test_two_first_saves_at_once_store_a_detail_once():
    tenant, h = await account()
    async with client() as c:
        await asyncio.gather(*(c.put("/api/company/vault", headers=h, json={"gstin": g}) for g in ("27ABCDE1234F1Z5", "27ABCDE1234F2Z5")))
        await c.put("/api/company/vault", headers=h, json={"gstin": "27ABCDE1234F9Z5"})
        assert (await c.get("/api/company/vault", headers=h)).json()["gstin"] == "27ABCDE1234F9Z5"
        png = io.BytesIO()
        from PIL import Image
        Image.new("RGB", (40, 10)).save(png, "PNG")
        await asyncio.gather(*(c.post("/api/company/letterhead/upload", headers=h, files={"file": ("a.png", png.getvalue(), "image/png")},
                                      data={"position": p}) for p in ("header", "footer")))
        head = await c.get("/api/company/letterhead", headers=h)
        assert head.status_code == 200 and head.json()["header_image_data_url"] and head.json()["footer_image_data_url"]
    async with db_session() as db:
        assert (await db.execute(select(func.count()).where(CompanyFact.tenant_id == tenant, CompanyFact.fact_key.in_(
            ("gstin", "company_letterhead_config"))))).scalar_one() == 2


async def test_letterhead_with_two_old_rows_opens_and_heals():
    tenant, h = await account()
    async with db_session() as db:
        for i in range(2):
            db.add(CompanyFact(id=uuid.uuid4(), tenant_id=tenant, fact_category="letterhead", fact_key="company_letterhead_config",
                               json_payload={"header_text": str(i)}, verification_status="verified"))
        await db.commit()
    async with client() as c:
        assert (await c.get("/api/company/letterhead", headers=h)).status_code == 200
        assert (await c.put("/api/company/letterhead", headers=h, json={"header_text": "Asha"})).status_code == 200
        assert (await c.get("/api/company/letterhead", headers=h)).json()["header_text"] == "Asha"


# ── Sign-up ──

async def test_the_same_signup_sent_twice_makes_one_account():
    email = f"twice_{uuid.uuid4().hex[:8]}@example.in"
    body = {"email": email, "password": "Password123!", "company_name": "Asha"}
    async with client() as c:
        codes = sorted(r.status_code for r in await asyncio.gather(*(c.post("/api/auth/register", json=body) for _ in range(3))))
    assert codes == [201, 409, 409]


async def test_no_company_name_is_made_up(monkeypatch):
    from app.services.email_service import EmailService

    async def good(self, **kw):
        return True, "ok"
    monkeypatch.setattr(EmailService, "verify_otp", good)
    async with client() as c:
        r = (await c.post("/api/auth/otp/verify", json={"email": f"rajesh_{uuid.uuid4().hex[:6]}@example.in", "otp": "123456"})).json()
        assert r["is_new_user"]
        me = (await c.get("/api/auth/me", headers={"Authorization": f"Bearer {r['access_token']}"})).json()
    assert me["company_name"] == ""


# ── Payments ──

class Razorpay:
    """Stands in for httpx.AsyncClient: what each order was paid with."""
    paid: dict[str, list] = {}

    def __init__(self, *a, **k): ...
    async def __aenter__(self): return self
    async def __aexit__(self, *a): ...

    async def get(self, url, **k):
        items = Razorpay.paid.get(url.split("/orders/")[1].split("/")[0], []) if "/orders/" in url else None
        body = {"items": items} if items is not None else {"status": "authorized", "amount": 49900}

        class R:
            status_code = 200
            def json(self): return body
        return R()


@pytest.fixture
def razorpay(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "razorpay_key_id", "rzp_test_x")
    monkeypatch.setattr(s, "razorpay_key_secret", "secret")
    monkeypatch.setattr(open_orders.httpx, "AsyncClient", Razorpay)
    Razorpay.paid = {}
    return Razorpay


async def order(tenant, age=timedelta(minutes=5), **k):
    oid = f"order_{uuid.uuid4().hex[:12]}"
    async with db_session() as db:
        db.add(PaymentOrder(id=uuid.uuid4(), tenant_id=tenant, plan_id="growth_pack", plan_name="Active Bidder", order_id=oid, receipt="r",
                            amount_paise=49900, amount_inr=499, credits_to_grant=500, mode="razorpay", status=k.pop("status", "created"),
                            created_at=datetime.utcnow() - age, **k))
        await db.commit()
    return oid


async def balance(tenant):
    async with db_session() as db:
        return (await db.execute(select(Tenant.credit_balance).where(Tenant.id == tenant))).scalar_one()


async def test_a_payment_confirmed_late_is_credited_once_without_the_webhook(razorpay):
    import hashlib
    import hmac
    tenant, h = await account()
    oid, pid = await order(tenant), f"pay_{uuid.uuid4().hex[:10]}"
    sig = hmac.new(b"secret", f"{oid}|{pid}".encode(), hashlib.sha256).hexdigest()
    async with client() as c:
        r = await c.post("/api/plans/razorpay/verify-payment", headers=h, json={
            "razorpay_order_id": oid, "razorpay_payment_id": pid, "razorpay_signature": sig, "plan_id": "growth_pack"})
        assert r.status_code == 202 and await balance(tenant) == 0
        razorpay.paid[oid] = [{"id": pid, "status": "captured", "amount": 49900, "method": "upi"}]
        got = await asyncio.gather(*(c.post("/api/plans/razorpay/check-open", headers=h) for _ in range(3)))
        assert sorted(g.json()["credited"] for g in got) == [0, 0, 1]
    assert await balance(tenant) == 500


async def test_open_orders_are_asked_about_and_underpaid_ones_are_not_credited(razorpay):
    a, _ = await account()
    b, _ = await account()
    paid, short, failed_first = await order(a), await order(b), await order(a, status="failed")
    razorpay.paid = {paid: [{"id": "pay_" + paid, "status": "captured", "amount": 49900}],
                     short: [{"id": "pay_" + short, "status": "captured", "amount": 100}],
                     failed_first: [{"id": "p0", "status": "failed", "amount": 49900}, {"id": "pay_" + failed_first, "status": "captured", "amount": 49900}]}
    await open_orders.settle_open_orders(a)
    await open_orders.settle_open_orders(b)
    assert (await balance(a), await balance(b)) == (1000, 0)


async def test_nobody_who_paid_is_told_nothing_was_charged(razorpay):
    from app.services import lifecycle_emails
    from app.services.lifecycle_emails import _candidates
    tenant, _ = await account()
    async with db_session() as db:
        user = (await db.execute(select(User).where(User.tenant_id == tenant))).scalar_one()
        uid, t = user.id, await db.get(Tenant, tenant)
        assert lifecycle_emails.open_orders is open_orders
    await order(tenant, timedelta(days=3), user_id=uid, payment_id="pay_known")
    async with db_session() as db:
        user, t = await db.get(User, uid), await db.get(Tenant, tenant)
        assert "abandoned_checkout" not in [k for k, *_ in (await _candidates(db, [(user, t)], datetime.utcnow(), False))[uid]]
    await order(tenant, timedelta(days=3), user_id=uid)
    async with db_session() as db:
        user, t = await db.get(User, uid), await db.get(Tenant, tenant)
        assert "abandoned_checkout" in [k for k, *_ in (await _candidates(db, [(user, t)], datetime.utcnow(), False))[uid]]


async def test_an_invoice_carries_the_indian_date(razorpay):
    tenant, h = await account()
    oid = await order(tenant, status="paid", invoice_no=f"INV-{uuid.uuid4().hex[:8]}", paid_at=datetime(2027, 3, 31, 20, 0))
    async with db_session() as db:
        no = (await db.execute(select(PaymentOrder.invoice_no).where(PaymentOrder.order_id == oid))).scalar_one()
    async with client() as c:
        r = await c.get(f"/api/plans/invoice/{no}", headers=h)
    assert r.json()["invoice_date"] == "01 April 2027"


async def test_documents_left_processing_are_closed_when_the_job_gives_up(answer):
    tenant, h = await account()
    async with client() as c:
        d = (await add(c, h, TURNOVER, "Turnover certificate.txt", later="true")).json()
    await company_papers.fail({"doc_id": d["id"], "auto": True})
    async with db_session() as db:
        doc = await db.get(CompanyDocument, uuid.UUID(d["id"]))
        assert (doc.analysis_status, doc.doc_type) == ("failed", "ca_turnover_cert")


# ── Reading ──

async def test_an_english_tender_with_a_first_page_in_an_old_hindi_font_keeps_its_value():
    """Such files were read as English, and the page with the work, value and dates stayed "dk;Z dk uke"."""
    from app.services import language_pages
    from app.services.ingestion import PageIR
    doc = pymupdf.open()
    doc.new_page().insert_text((50, 80), "fnukad % 09@01@25\ndk;Z dk uke\nvuqekfur ykxr #- 98]000 gS vkSj dk;Z ds fy, fufonk", fontsize=11)
    doc.new_page().insert_text((50, 80), "The bidder shall submit the bid security and the bid is to be signed by the tenderer.", fontsize=11)
    pages = [PageIR(page_number=i + 1, text=p.get_text(), char_count=len(p.get_text()), extraction_method="pymupdf") for i, p in enumerate(doc)]
    out = language_pages.convert_old_fonts(pages, doc.tobytes())
    assert "कार्य का नाम" in out[0].text and "98,000" in out[0].text and "09/01/25" in out[0].text
    assert out[1] is pages[1]


@pytest.mark.asyncio
async def test_a_misread_gstin_is_never_saved_by_itself_or_with_the_rest():
    """One wrong character showed only in the paid bid file, as a reason the bid would be rejected."""
    from app.services import company_facts as cf
    good, bad = "27AAKFA4321M1ZD", "27AAKFA4327M1ZD"
    assert cf.valid_gstin(good) and not cf.valid_gstin(bad)
    fact = lambda n: CompanyFact(id=uuid.uuid4(), fact_category=cf.PENDING, fact_key="pending:x", raw_value=n, verification_status="needs_confirmation",  # noqa: E731
                                 json_payload=cf._proposal("registration", "gstin", raw=n))
    assert len(cf.sure_ones([fact(good)])) == 1 and cf.sure_ones([fact(bad)]) == []
    with pytest.raises(cf.NotReady, match="One character"):
        cf._apply_edits(cf.target_of(fact(bad)), {})
    assert cf._apply_edits(cf.target_of(fact(bad)), {"number": good})["raw"] == good
