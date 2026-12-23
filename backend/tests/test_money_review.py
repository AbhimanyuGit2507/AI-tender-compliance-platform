"""Ways money could leak that an independent review found: each one stays closed."""
import asyncio
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.core.config import get_settings
from app.models import CreditLedgerEntry, PaymentOrder, Tender, User
from app.services import credits as cs
from app.services import ingestion, memberships
from tests import test_reading_pipeline as reading
from tests.platform_helpers import WEBHOOK_SECRET, auth, buy, client, company, db_session, order, wallet, webhook

pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def _secret(monkeypatch):
    monkeypatch.setattr(get_settings(), "razorpay_webhook_secret", WEBHOOK_SECRET)


def ref(p):
    return f"{p}_{uuid.uuid4().hex[:12]}"


async def second(user_id, name="B Co"):
    async with db_session() as db:
        t = await memberships.create_company(db, user_id, name)
        await db.commit()
        return t.id


async def move(user_id, a, b, n):
    async with db_session() as db:
        await cs.transfer(db, user_id, a, b, n, uuid.uuid4().hex)
        await db.commit()


async def owed(t):
    async with db_session() as db:
        return await cs.credits_owed(db, t)


async def test_a_refund_follows_credits_moved_to_other_companies():
    a, u, _ = await company()
    b, c3 = await second(u), await second(u, "C Co")
    async with client() as c:
        _, pay = await buy(c, a, u)
        await move(u, a, b, 400)
        await move(u, b, c3, 150)
        r = {"id": ref("rfnd"), "payment_id": pay, "amount": 49900}
        await webhook(c, "refund.processed", refund=r)
        await webhook(c, "refund.processed", refund=r)
        assert [await wallet(x) for x in (a, b, c3)] == [(0, 0)] * 3 and await owed(a) == 0
        await webhook(c, "refund.failed", refund=r)
    assert [await wallet(x) for x in (a, b, c3)] == [(100, 100), (250, 250), (150, 150)]
    async with db_session() as db:
        for t, n in ((a, 100), (b, 250), (c3, 150)):
            lots = await cs.open_lots(db, t)
            assert sum(x.remaining for x in lots) == n and all(x.expires_at for x in lots), "given back with their expiry date"


async def test_a_refund_leaves_the_other_companys_own_credits_alone():
    a, u, _ = await company()
    b = await second(u)
    async with client() as c:
        _, pay = await buy(c, a, u)
        await buy(c, b, u)
        await move(u, a, b, 500)
        async with db_session() as db:
            assert await cs.charge(db, b, u, "bid_file", await _tender(db, b))
            await db.commit()
        await webhook(c, "refund.processed", refund={"id": ref("rfnd"), "payment_id": pay, "amount": 49900})
    left, ledger = await wallet(b)
    assert left == ledger and left + (0 - await owed(a)) == 440, "500 of its own, less what was spent"
    assert left >= 440


async def _tender(db, tenant):
    t = Tender(tenant_id=tenant, title="x", status="ready")
    db.add(t)
    await db.flush()
    return t.id


async def test_a_dispute_settled_by_a_refund_gives_nothing_back():
    t, u, _ = await company()
    async with client() as c:
        _, pay = await buy(c, t, u)
        d = {"id": ref("disp"), "payment_id": pay, "amount": 49900, "amount_deducted": 0}
        r = {"id": ref("rfnd"), "payment_id": pay, "amount": 49900}
        await webhook(c, "payment.dispute.created", dispute=d)
        await webhook(c, "refund.processed", refund=r)
        await webhook(c, "payment.dispute.closed", dispute=d)
        assert await wallet(t) == (0, 0) and await owed(t) == 0
        await webhook(c, "refund.failed", refund=r)  # and if that refund did not go through after all
        assert await wallet(t) == (500, 500)


async def test_a_dispute_settled_by_half_a_refund_gives_the_other_half_back():
    t, u, _ = await company()
    async with client() as c:
        _, pay = await buy(c, t, u)
        d = {"id": ref("disp"), "payment_id": pay, "amount": 49900, "amount_deducted": 0}
        await webhook(c, "payment.dispute.created", dispute=d)
        await webhook(c, "refund.processed", refund={"id": ref("rfnd"), "payment_id": pay, "amount": 24950})
        await webhook(c, "payment.dispute.closed", dispute=d)
    assert await wallet(t) == (250, 250)
    async with db_session() as db:
        lots = await cs.open_lots(db, t)
    assert [x.remaining for x in lots] == [250] and lots[0].expires_at


async def test_a_late_failed_event_never_undoes_a_paid_order():
    t, u, _ = await company()
    oid, pay = await order(t, u), ref("pay")
    async with client() as c:
        async with db_session() as x:
            o = (await x.execute(select(PaymentOrder).where(PaymentOrder.order_id == oid).with_for_update())).scalar_one()
            late = asyncio.create_task(webhook(c, "payment.failed", payment={"id": "pay_first_try", "order_id": oid, "amount": 49900}))
            await asyncio.sleep(0.5)
            await cs.settle_purchase(x, o, pay, "upi", "razorpay_webhook")
            await x.commit()
        await late
    async with db_session() as db:
        o = (await db.execute(select(PaymentOrder).where(PaymentOrder.order_id == oid))).scalar_one()
    assert (o.status, o.payment_id) == ("paid", pay)


async def test_a_refund_during_the_purchase_is_not_missed():
    t, u, _ = await company()
    oid, pay = await order(t, u), ref("pay")
    async with client() as c:
        async with db_session() as x:
            o = (await x.execute(select(PaymentOrder).where(PaymentOrder.order_id == oid).with_for_update())).scalar_one()
            await cs.settle_purchase(x, o, pay, "upi", "razorpay_webhook")
            refund = asyncio.create_task(webhook(c, "refund.processed", refund={"id": ref("rfnd"), "payment_id": pay, "amount": 49900}))
            await asyncio.sleep(0.5)
            await x.commit()
        await refund
    assert await wallet(t) == (0, 0)


async def test_an_expired_pack_cannot_be_moved():
    from fastapi import HTTPException

    a, u, _ = await company()
    b = await second(u)
    async with client() as c:
        await buy(c, a, u)
    async with db_session() as db:
        await db.execute(update(CreditLedgerEntry).where(CreditLedgerEntry.tenant_id == a).values(expires_at=datetime.utcnow() - timedelta(minutes=1)))
        await db.commit()
    with pytest.raises(HTTPException) as e:
        await move(u, a, b, 500)
    assert e.value.detail["available"] == 0


async def test_leaving_an_employer_does_not_use_up_its_free_read():
    employer, _, _ = await company(name="Employer")
    async with db_session() as db:
        m = User(tenant_id=employer, role="member", email=f"{uuid.uuid4().hex}@example.in", email_verified=True)
        db.add(m)
        await db.commit()
        await memberships.leave_company(db, m.id, employer)
        await db.commit()
        home = (await db.get(User, m.id)).tenant_id
        added = await memberships.create_company(db, m.id, "Another")
        assert await cs.allowance_scope(db, home) == home and await cs.allowance_scope(db, added.id) == home


async def test_a_double_click_on_import_makes_and_charges_one_tender(monkeypatch):
    from app.api import discovery

    t, _, token = await company(credits=100)

    async def listed(db, user, irn):
        await asyncio.sleep(0.3)
        return None, {"title": "T", "documents": []}
    monkeypatch.setattr(discovery, "_require_feed", lambda: None)
    monkeypatch.setattr(discovery, "_listed_tender", listed)
    async with client() as c:
        rs = await asyncio.gather(*[c.post("/api/discovery/ITR12345678/import", headers=auth(token)) for _ in range(3)])
    assert len({r.json()["tender_id"] for r in rs}) == 1 and await wallet(t) == (100, 100), "the day's free read, once"


async def test_a_tender_without_files_cannot_be_charged_for_reading():
    t, _, token = await company(credits=30)
    async with db_session() as db:
        tid = await _tender(db, t)
        await db.commit()
    async with client() as c:
        r = await c.post(f"/api/tenders/{tid}/process", headers=auth(token))
    assert (r.status_code, r.json()["detail"]["code"]) == (422, "no_documents") and await wallet(t) == (30, 30)


@pytest.mark.parametrize("bad_first", [True, False])
async def test_a_broken_file_beside_a_good_one_is_neither_a_refund_nor_a_failure(monkeypatch, bad_first):
    async def embed(self, texts):
        return [[0.1] * 384 for _ in texts]
    monkeypatch.setattr("app.services.embeddings.EmbeddingService.embed_texts", embed)
    reading.AI().install(monkeypatch)
    t, tid = await reading.tender()
    paid = await reading.balance(t)
    bad = await reading.add_doc(t, tid, b"%PDF-1.4 broken", "a.pdf")
    good = await reading.add_doc(t, tid, reading.pdf([reading.NIT_TEXT]), "b.pdf")
    for d in ([bad, good] if bad_first else [good, bad]):
        await ingestion.run_direct_ingestion(**d)
    assert (await reading.load(tid)).status == "ready" and await reading.balance(t) == paid


async def test_two_broken_files_failing_together_are_refunded(monkeypatch):
    reading.AI().install(monkeypatch)
    t, tid = await reading.tender()
    paid = await reading.balance(t)
    docs = [await reading.add_doc(t, tid, b"%PDF-1.4 broken", f"{n}.pdf") for n in "ab"]
    await asyncio.gather(*[ingestion.fail_document(d["tenant_id"], d["tender_id"], d["doc_id"], "broken", "parse_failed") for d in docs])
    assert (await reading.load(tid)).status == "error" and await reading.balance(t) == paid + cs.PRODUCT_COSTS["read"]


async def test_a_payment_refunded_in_full_no_longer_counts_as_a_purchase():
    t, u, _ = await company()

    async def bought():
        async with db_session() as db:
            return await cs.has_purchased(db, t)
    async with client() as c:
        _, pay = await buy(c, t, u)
        half = {"payment_id": pay, "amount": 24950}
        assert await bought()
        await webhook(c, "refund.processed", refund={"id": ref("rfnd"), **half})
        assert await bought()
        await webhook(c, "refund.processed", refund={"id": ref("rfnd"), **half})
        assert not await bought()
        await buy(c, t, u)
        assert await bought()
