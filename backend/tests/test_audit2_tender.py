"""Second audit round, the tender after it was read: each test here failed before its fix."""
from __future__ import annotations

import io
from types import SimpleNamespace

import pytest
import pytest_asyncio
from openpyxl import Workbook

from app.services import corrigendum_apply
from app.services.bidpack.boq_pricing import compute
from app.services.boq_parse import parse_sheet
from app.services.clause_choice import join
from app.services.clause_terms import is_term
from app.services.verdict import assess, make_context
from tests.golden_verdict.cases import req, tender, work
from tests.test_reading_pipeline import AI, NIT_TEXT, _cheap_vectors, pdf  # noqa: F401

# ── Conditions that were set aside or swallowed ─────────────────────

A = "One similar work of value not less than Rs. 19.30 lakhs"
B = "Two similar works each of value not less than Rs. 14.48 lakhs"
C = "Three similar works each of value not less than Rs. 9.65 lakhs"
T = "Average annual turnover of the last three years shall be at least Rs. 5 crore"


def _row(snippet, title="Similar work", category="experience"):
    return {"category": category, "title": title, "exact_snippet": snippet, "numeric_value": None, "unit": None, "page_number": 1}


def _judge(rows, facts):
    ctx, everything = make_context(tender(), [req(r["title"], r["category"], r["exact_snippet"]) for r in rows], facts, [], [])
    return assess(ctx, everything)


@pytest.mark.parametrize("text", [
    "Bidders are advised to note that only labour co-operative societies can take part in this tender.",
    "The bidder is cautioned that firms whose contract was terminated in the last three years shall not be allowed to bid.",
    "Contractors whose earlier roads under defect liability period are not repaired shall not be allowed to take part.",
    "Bidders are requested to submit EMD by demand draft at this office before the closing time.",
    "Bidders are requested to deposit the tender fee of Rs. 5000 online.",
    "The successful bidder shall sign the agreement in 7 days. Only women's self help groups can quote.",
    "The bidder is advised that a hot mix plant within 60 km of the site is compulsory.",
    "Tenderers must read the conditions. Bidders with more than three works in progress will be rejected.",
    "Additional performance security shall be submitted with the bid for rates below 10%.",
])
def test_a_condition_in_polite_words_stays_a_condition(text):
    """One of these left the count as "advice", so a bidder who is shut out could be shown Eligible."""
    assert is_term(text) is False
    ctx, everything = make_context(tender(), [req("Condition", "other", text)], [], [], [])
    a = assess(ctx, everything)
    assert a.rows[0].ev.group != "term" and a.open_rows


@pytest.mark.parametrize("text", [
    "The successful bidder shall furnish a performance guarantee of 5% within 7 days.",
    "If the successful bidder fails to sign the agreement, the earnest money shall be forfeited.",
    "Canvassing in connection with tenders is strictly prohibited and the tenders submitted by contractors who resort to canvassing will be liable to rejection.",
])
def test_terms_for_the_winner_stay_out_of_the_count(text):
    assert is_term(text) is True


@pytest.mark.parametrize("number", ["2.", "(d)", "4.2"])
def test_the_clause_after_the_list_is_no_way_of_the_list(number):
    """"any one of the following: (a) .. (b) .. (c) ..  2. Turnover": the turnover became a fourth way, so one work met it."""
    page = f"The bidder should have completed any one of the following in the last 7 years:\n(a) {A}\n(b) {B}\n(c) {C}\n{number} {T}."
    out = join([_row(A), _row(B), _row(C), _row(T, "Turnover", "financial")], [page])
    assert [r["title"] for r in out] == ["Similar work", "Turnover"]
    a = _judge(out, [work(15400000)])
    assert [r.ev.status for r in a.rows] == ["COMPLIANT", "MISSING"]


def test_two_unlike_ways_of_one_list_still_join():
    n = "Net worth of at least Rs. 2 crore"
    assert len(join([_row(T, "Turnover", "financial"), _row(n, "Net worth", "financial")], [f"any one of the following: (a) {T} (b) {n}"])) == 1


def test_or_only_before_the_last_way_turns_nobody_away():
    page = f"In the last 7 years the bidder completed:\n(a) {A},\n(b) {B}, or\n(c) {C}\n"
    a = _judge(join([_row(A), _row(B), _row(C)], [page]), [work(15400000)])
    assert a.verdict == "CONDITIONALLY_ELIGIBLE" and a.rows[0].ev.status == "COMPLIANT" and a.rows[1].ev.confirmable


# ── BOQ ─────────────────────────────────────────────────────────────

@pytest_asyncio.fixture
async def cheap(monkeypatch):
    """No real AI, and nothing left in the queue for other tests."""
    from sqlalchemy import text

    from app.core.database import db_session
    yield AI().install(monkeypatch)
    async with db_session() as db:
        await db.execute(text("DELETE FROM jobs WHERE status IN ('queued', 'running')"))


def test_money_columns_in_lakhs_become_rupees():
    """"Amount (Rs. in lakhs)" 2.5 was read as Rs. 2.50, so the estimate and every percentage against it were wrong."""
    head = ["S.No", "Description", "Qty", "Unit", "Rate (Rs.)", "Amount (Rs. in lakhs)"]
    s = parse_sheet([head, [1, "Earth work", 1000, "cum", 250, 2.5]])
    assert (s.items[0].estimated_rate, s.items[0].amount) == (250, 250000)
    s = parse_sheet([["(Rs. in lakhs)"], ["S.No", "Name of work", "Amount"], [1, "Civil work", 45.5]])
    assert s.items[0].amount == 4550000
    for line in (["Estimated cost (Rs. in lakhs): 45.20"], ["Estimated cost (Rs. in lakhs)", 45.2]):
        assert parse_sheet([line, ["S.No", "Name of work", "Amount"], [1, "Civil work", 4520000]]).items[0].amount == 4520000


@pytest.mark.parametrize("head", ["Rate including GST", "Rate (excl. GST) in Rs"])
def test_a_rate_column_that_names_gst_is_a_rate(head):
    s = parse_sheet([["Sr. No.", "Description of Work", "Unit", "Qty", head, "GST %"], [1, "X work", "Nos", 5, 100, 18]])
    assert s.items[0].estimated_rate == 100


@pytest.mark.parametrize("head", [["अ.क्र.", "कामाचा तपशील", "परिमाण", "एकक", "दर", "रक्कम"], ["ક્રમ", "કામની વિગત", "જથ્થો", "એકમ", "ભાવ", "રકમ"]])
def test_marathi_and_gujarati_sheets_are_read(head):
    s = parse_sheet([head, ["१", "खोदकाम", "१००", "घन मी", "२५०", "२५०००"]])
    assert [(i.quantity, i.estimated_rate, i.amount) for i in s.items] == [(100, 250, 25000)]


def _line(**k):
    return SimpleNamespace(**{"id": "1", "item_no": "1", "description": "Earth work", "unit": "100 sqm", "quantity": 1200, "estimated_rate": 25000,
                              "amount": 300000, "quoted_rate": None, "remarks": None, "is_modified_by_corrigendum": False} | k)


def test_a_rate_for_a_hundred_units_is_not_multiplied_by_every_unit():
    """1,200 sqm at Rs. 25,000 per 100 sqm: the bidder's total was shown a hundred times too high."""
    from openpyxl import load_workbook

    from app.services.bidpack import boq_export
    it = _line(quoted_rate=24000)
    price = compute([it], {"basis": "item"}, {})
    assert (price["quoted"], price["percent"]) == ("288000.00", "-4.00")
    book = load_workbook(io.BytesIO(boq_export.new_workbook(SimpleNamespace(title="T", reference_no=None, authority=None), [it], price)))
    assert "/100" in book.worksheets[0]["H5"].value
    assert compute([_line(quoted_rate=24000, quantity=12)], {"basis": "item"}, {})["quoted"] == "288000.00"
    assert compute([_line(quoted_rate=250, estimated_rate=None, amount=None)], {"basis": "item"}, {})["quoted"] == "300000.00"


def _book(*rows) -> bytes:
    wb = Workbook()
    for r in (["S.No", "Description of item", "Qty", "Unit", "Rate", "Amount"], *rows):
        wb.active.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


CONCRETE, STEEL, PAINT = [1, "Cement concrete 1:2:4", 100, "cum", 6000, 600000], [2, "Steel reinforcement", 2000, "kg", 80, 160000], [3, "Painting two coats", 500, "sqm", 40, 20000]


async def _shop_with_boq(*files):
    from tests.test_audit_tender_path import Shop
    shop = await Shop().open()
    tid = await shop.read(("NIT.pdf", pdf(NIT_TEXT)))
    for name, content in files:
        await _add(shop, tid, name, content)
    return shop, tid


async def _add(shop, tid, name, content, category=None):
    from tests.test_audit_tender_path import drain
    res = await shop.http.post(f"/api/tenders/{tid}/documents", files=[("files", (name, content, "application/octet-stream"))], data={"category": category} if category else {})
    assert res.status_code == 202, res.text
    await drain(tid)


@pytest.mark.asyncio
async def test_replace_boq_replaces_and_keeps_the_typed_rates(cheap):
    """"Replace BOQ" added the new lines to the old ones: the price was counted twice."""
    shop, tid = await _shop_with_boq(("BOQ.xlsx", _book(CONCRETE, STEEL, PAINT)))
    items = (await shop.http.get(f"/api/boq/{tid}")).json()["items"]
    await shop.http.put(f"/api/boq/{tid}/rates", json={"rates": [{"item_id": i["id"], "quoted_rate": "10"} for i in items]})
    await _add(shop, tid, "new.xlsx", _book([1, "Cement concrete 1:2:4", 150, "cum", 6000, 900000], [2, "Something else", 5, "no", 10, 50]), "boq")
    after = (await shop.http.get(f"/api/boq/{tid}")).json()
    assert sorted((i["description"], i["quantity"], i["quoted_rate"]) for i in after["items"]) == [("Cement concrete 1:2:4", 150.0, 10.0), ("Something else", 5.0, None)]
    # Reading every file again (another language, or a retry) does not bring the replaced one back.
    assert (await shop.http.post(f"/api/tenders/{tid}/process")).status_code == 200
    from tests.test_audit_tender_path import drain
    await drain(tid)
    again = (await shop.http.get(f"/api/boq/{tid}")).json()["items"]
    assert sorted((i["description"], i["quoted_rate"]) for i in again) == [("Cement concrete 1:2:4", 10.0), ("Something else", None)]
    await shop.http.aclose()


@pytest.mark.asyncio
async def test_the_same_boq_twice_counts_once_and_two_lots_count_twice(cheap):
    lot2 = _book([1, "Cement concrete 1:2:4", 40, "cum", 6000, 240000], [2, "Steel reinforcement", 900, "kg", 80, 72000], [3, "Painting two coats", 10, "sqm", 40, 400])
    shop, tid = await _shop_with_boq(("BOQ.xlsx", _book(CONCRETE, STEEL, PAINT)), ("copy of BOQ.xlsx", _book(CONCRETE, STEEL, PAINT)))
    assert (await shop.http.get(f"/api/boq/{tid}")).json()["total_estimated_amount"] == 780000
    await _add(shop, tid, "BOQ lot 2.xlsx", lot2)
    assert (await shop.http.get(f"/api/boq/{tid}")).json()["total_estimated_amount"] == 780000 + 312400
    await _add(shop, tid, "Revised BOQ.xlsx", _book([1, "Cement concrete 1:2:4", 120, "cum", 6000, 720000], STEEL, PAINT))
    rows = (await shop.http.get(f"/api/boq/{tid}")).json()["items"]
    changed = [i for i in rows if i["is_modified_by_corrigendum"]]
    assert [(i["description"], i["quantity"]) for i in changed] == [("Cement concrete 1:2:4", 120.0)], rows
    await shop.http.aclose()


# ── Two people, or one person and a slow AI, on the same tender ─────

@pytest.mark.asyncio
async def test_answers_typed_while_the_bid_file_is_made_stay(monkeypatch):
    """"Update" waits for the AI; what a colleague saved meanwhile was overwritten with the answers from before."""
    from app.api import generation
    from tests import test_bidpack_api as bp
    router = bp.Router()
    monkeypatch.setattr(generation, "get_llm_router", lambda: router)
    _, tid, h = await bp.setup()
    base = f"/api/generation/{tid}"
    async with bp.client() as c:
        await c.post(f"{base}/compile", json={"doc_type": "all"}, headers=h)
        inner = router.generate

        async def slow(prompt="", **kw):
            assert (await c.put(f"{base}/pack", json={"answers": {"place": "Nagpur"}}, headers=h)).status_code == 200
            return await inner(prompt, **kw)

        router.generate = slow
        assert (await c.post(f"{base}/compile", json={"doc_type": "methodology", "custom_fields": {"bank_name": "SBI"}}, headers=h)).status_code == 200
        from app.models.models import BidPack
        async with bp.db_session() as db:
            row = (await db.execute(bp.select(BidPack).where(BidPack.tender_id == tid))).scalar_one()
            assert (row.answers_jsonb or {}).get("place") == "Nagpur"


@pytest.mark.asyncio
async def test_a_corrigendum_accepted_during_the_second_look_stays(fake_llm, monkeypatch):
    from app.core.database import db_session
    from app.models import Tender
    from app.services import ingestion
    from tests import test_look_again_api as la
    _, tid, h = await la.read_tender()
    fake_llm.content = la.SAID
    inner = ingestion.IngestionEngine._look_again

    async def slow(self, *a, **k):
        async with db_session() as db:
            t = await db.get(Tender, tid)
            t.summary_jsonb = {**(t.summary_jsonb or {}), "bid_validity_days": 180, "corrigendum_values": {"bid_validity_days": {"old": None, "new": 180}}}
            await db.commit()
        return await inner(self, *a, **k)

    monkeypatch.setattr(ingestion.IngestionEngine, "_look_again", slow)
    async with la.client() as c:
        assert (await c.post(f"/api/tenders/{tid}/look-again", headers=h)).status_code == 200
        s = (await c.get(f"/api/tenders/{tid}", headers=h)).json()
        assert s["summary"]["bid_validity_days"] == 180 and s["pbg_percent"] == 5.0
    async with db_session() as db:
        assert "bid_validity_days" in (await db.get(Tender, tid)).summary_jsonb["corrigendum_values"]


@pytest.mark.asyncio
async def test_a_file_that_was_not_read_keeps_the_answer_open(fake_llm):
    """"Eligible" was shown although an annexure had failed and nobody knew what the corrigendum changes."""
    from app.core.database import db_session
    from app.models import TenderDocument
    from tests import test_verdict_api as va
    tenant, tid, h = await va.setup(facts=va.turnover(9 * va.CR), reqs=[dict(
        category="financial", title="Average annual turnover", numeric_value=5 * va.CR, page_number=12, clause_ref="3.1",
        exact_snippet="Average annual turnover of Rs. 5 Crore in the last three financial years.")])

    async def add(name, status, note=None, category="other"):
        async with db_session() as db:
            db.add(TenderDocument(tenant_id=tenant, tender_id=tid, filename=name, doc_category=category, storage_key="x", processing_status=status, processing_error=note))
            await db.commit()

    async def verdict_now(c):
        m = (await c.get(f"/api/compliance/{tid}", headers=h)).json()
        return m["eligibility_verdict"], " ".join(m["decision"]["holds"])

    await add("nit.pdf", "done", category="nit")
    async with va.client() as c:
        await c.post(f"/api/compliance/{tid}/check", headers=h)
        assert (await verdict_now(c))[0] == "ELIGIBLE"
        await add("BOQ.xlsx", "error", category="boq")
        assert (await verdict_now(c))[0] == "ELIGIBLE"
        await add("Annexure 3.pdf", "error", "Processing failed.")
        verdict, holds = await verdict_now(c)
        assert verdict != "ELIGIBLE" and "Annexure 3.pdf" in holds
        await add("Annexure 3.pdf", "done")
        assert (await verdict_now(c))[0] == "ELIGIBLE"
        await add("Corrigendum 1.pdf", "done", "Changes could not be detected (AI service unavailable). Re-upload the corrigendum later.", "corrigendum")
        verdict, holds = await verdict_now(c)
        assert verdict != "ELIGIBLE" and "Corrigendum 1.pdf" in holds


# ── Corrigendum ─────────────────────────────────────────────────────

@pytest.mark.parametrize("text,whole", [
    ("The above tender is hereby cancelled due to administrative reasons.", True), ("This NIT stands withdrawn.", True),
    ("e-Tender No. 12/2026-27 has been cancelled by the competent authority.", True), ("Bids invited vide NIT No. 4 are hereby cancelled.", True),
    ("CANCELLATION NOTICE\nTender Id 2026_PWD_11 has been scrapped.", True),
    ("उपरोक्त निविदा निरस्त की जाती है।", True), ("सदर निविदा रद्द करण्यात येत आहे.", True), ("આ ટેન્ડર રદ કરવામાં આવે છે.", True),
    ("OFFICE OF THE EXECUTIVE ENGINEER\nCORRIGENDUM\nThe tender for the work of construction of road from Nagpur\nto Katol invited vide NIT No. 12 is hereby cancelled and a fresh NIT may be issued", True),
    ("The tender is cancelled if no bid is received.", False), ("If the tender is cancelled, the EMD shall be refunded.", False), ("The department reserves the right to cancel the tender.", False),
    ("The bid of any firm found blacklisted is cancelled.", False), ("Clause 4.2 of the tender is hereby withdrawn.", False),
    ("Lot 2 of this tender is cancelled.", False), ("Corrigendum No. 1 to the tender is cancelled.", False), ("Tender fee is withdrawn.", False),
    ("यदि निविदा निरस्त की जाती है तो धरोहर राशि वापस होगी।", False), ("The tender has not been cancelled.", False),
    ("The pre-bid meeting of this tender is cancelled.", False), ("In case tender is cancelled no claim is allowed.", False)])
def test_only_words_that_end_the_whole_tender_cancel_it(text, whole):
    from app.services.corrigendum_apply import cancellation
    assert bool(cancellation(text)) is whole


@pytest.mark.asyncio
@pytest.mark.parametrize("listed", [True, False])
async def test_a_cancelled_tender_stops_the_reminders_and_asks_for_the_emd(monkeypatch, listed):
    """Accepting "this tender is cancelled" changed nothing: reminders went on and the EMD was never due back."""
    from app.core.database import db_session
    from app.models import Instrument, Tender, TenderRequirement
    from tests import test_corrigendum_apply as co
    said = "The above tender is hereby cancelled due to administrative reasons."
    tenant, h, tid, _, rid, n = await co.setup(monkeypatch, [co.change("Turnover", said, 0)] if listed else [], text=f"CORRIGENDUM No. 2\n{said}")
    assert n == 1
    async with db_session() as db:
        db.add(Instrument(tenant_id=tenant, tender_id=tid, kind="emd", mode="dd", amount_inr=900000))
        await db.commit()
    async with co.client() as c:
        row, = (await c.get(f"/api/corrigendum/{tid}", headers=h)).json()
        assert row["cancels_tender"] and row["page_number"] == 1
        assert (await c.post(f"/api/corrigendum/{tid}/apply", headers=h, json={"change_ids": [row["id"]]})).status_code == 200
        assert (await c.get("/api/instruments/summary", headers=h)).json()["stuck"]["total_inr"] == 900000
    async with db_session() as db:
        t = await db.get(Tender, tid)
        assert (t.bid_stage, t.bid_stage_updated_at is not None) == ("cancelled", True)
        assert not (await db.get(TenderRequirement, rid)).is_superseded


@pytest.mark.asyncio
async def test_two_new_dates_are_not_accepted_in_one_go(monkeypatch):
    """"Accept all" took them in the order they were read: the date of the older corrigendum could win."""
    from app.core.database import db_session
    from app.models import CorrigendumChange
    from tests import test_corrigendum_apply as co
    a, b = "The last date of bid submission is extended to 15-12-2030 15:00 hrs", "The last date of bid submission is extended to 22-12-2030 15:00 hrs"
    tenant, h, tid, doc, _, n = await co.setup(monkeypatch, [co.change("Bid submission end date", a)], text=f"CORRIGENDUM\n{a}")
    async with db_session() as db:
        old = (await db.execute(co.select(CorrigendumChange).where(CorrigendumChange.tender_id == tid))).scalar_one()
        db.add(CorrigendumChange(tenant_id=tenant, tender_id=tid, corrigendum_doc_id=doc, field_name="Date", original_text="", updated_text=b, impact_type="major",
                                 field_key="closing_at", old_value_jsonb=old.old_value_jsonb, new_value_jsonb="2030-12-22T15:00"))
        await db.commit()
    async with co.client() as c:
        rows = (await c.get(f"/api/corrigendum/{tid}", headers=h)).json()
        both = await c.post(f"/api/corrigendum/{tid}/apply", headers=h, json={"change_ids": [r["id"] for r in rows]})
        assert both.status_code == 422 and "15 Dec 2030" in both.json()["detail"] and "22 Dec 2030" in both.json()["detail"]
        first, second = (next(r["id"] for r in rows if x in r["updated_text"]) for x in ("15-12", "22-12"))
        assert (await c.post(f"/api/corrigendum/{tid}/apply", headers=h, json={"change_ids": [first]})).status_code == 200
        left = next(r for r in (await c.get(f"/api/corrigendum/{tid}", headers=h)).json() if r["id"] == second)
        assert left["old_display"] == "15 Dec 2030, 15:00", "a waiting change is compared with the tender as it is now"


@pytest.mark.asyncio
async def test_a_stage_set_by_mistake_gives_the_emd_its_state_back():
    """Marked lost by mistake and set back: the EMD stayed "refund due" with a date, and its letters were offered for a live bid."""
    from tests.test_platform_emd import _case
    from tests.platform_helpers import client
    tid, iid, h = await _case()
    async with client() as c:
        await c.patch(f"/api/tenders/{tid}", json={"bid_stage": "lost"}, headers=h)
        await c.patch(f"/api/tenders/{tid}", json={"bid_stage": "submitted"}, headers=h)
        item = (await c.get("/api/instruments", headers=h)).json()[0]
        assert (item["status"], item["refund_due_on"], item["refund_rule"]) == ("active", None, None)
        # Set to refund due by a person, before the tender was over: that stays.
        await c.patch(f"/api/instruments/{iid}", json={"status": "refund_due"}, headers=h)
        await c.patch(f"/api/tenders/{tid}", json={"bid_stage": "lost"}, headers=h)
        await c.patch(f"/api/tenders/{tid}", json={"bid_stage": "won"}, headers=h)
        assert (await c.get("/api/instruments", headers=h)).json()[0]["status"] == "refund_due"


EXTENDED = "The last date for submission of bid is extended to 28/02/2031 up to 15:00 hrs."
EMD_NEW = "Earnest Money Deposit shall be read as Rs. 1,80,000 in place of Rs. 9,00,000."


def _tender():
    from datetime import datetime
    return SimpleNamespace(closing_at=datetime(2027, 1, 28, 15, 0), emd_inr=166400, estimated_value_inr=8320000,
                           summary_jsonb={"tender_fee_inr": 1000, "bid_opening_date": "2027-01-29"})


@pytest.mark.parametrize("text,found", [
    ("The last date for submission of bid is extended to 28/02/2027 up to 15:00 hrs.\nEarnest Money Deposit shall be read as Rs. 1,80,000 in place of Rs. 1,66,400.",
     {"closing_at": "2027-02-28T15:00", "emd_inr": 180000}),
    ("In EMD, in place of Rs. 1,66,400 read Rs. 1,80,000.", {"emd_inr": 180000}), ("For EMD Rs. 1,66,400/- read Rs. 1,80,000/-.", {"emd_inr": 180000}),
    ("EMD of Rs. 1,80,000 may be read instead of Rs. 1,66,400.", {"emd_inr": 180000}),
    ("निविदा जमा करने की अंतिम तिथि 28.01.2027 से बढ़ाकर 28.02.2027 सायं 5:00 बजे तक की जाती है।", {"closing_at": "2027-02-28T17:00"}),
    ("धरोहर राशि रु. 1,66,400 के स्थान पर रु. 1,80,000 पढ़ा जाये।", {"emd_inr": 180000}),
    ("With reference to NIT No. 11 dated 05.01.2027, the last date for submission of tenders is extended up to 28.02.2027.", {"closing_at": "2027-02-28T15:00"}),
    ("The last date of submission of bids is extended to 28.02.2027 at 15:00 hrs and the technical bids will be opened on 01.03.2027 at 15:30 hrs.",
     {"closing_at": "2027-02-28T15:00", "bid_opening_date": "2027-03-01T15:30"}),
    ("Particulars Existing Revised\nBid Submission End Date 28-01-2027 15:00 28-02-2027 15:00", {"closing_at": "2027-02-28T15:00"}),
    ("1. Estimated cost of the work is revised from Rs. 83.20 lakh to Rs. 90.00 lakh.\n2. Tender fee is revised to Rs. 2,000.",
     {"estimated_value_inr": 9000000, "tender_fee_inr": 2000}),
    # Nothing new, or no telling which value is new
    ("EMD shall be read as Rs. 1,66,400 in place of Rs. 1,80,000.", {}), ("The last date for submission of bids is 28/01/2027 15:00 hrs.", {}),
    ("The last date for submission of bids was extended from 14/01/2027 to 28/01/2027 15:00 hrs.", {}),
    ("The last date of submission of bids 28.01.2027 will not be extended beyond 28.02.2027.", {}),
    ("The last date for downloading the tender document is extended to 28.02.2027.", {}), ("EMD shall be valid up to 28.02.2027 in place of 28.01.2027.", {}),
    ("The last date of bid submission is extended to 28.02.2027 or 05.03.2027.", {}), ("EMD for MSE bidders is revised to Rs. 50,000.", {})])
def test_rules_read_the_new_value_or_nothing(text, found):
    from app.services.corrigendum_rules import find_changes
    assert {c.field.key: c.new for c in find_changes(text, _tender())} == found


def test_the_value_named_as_the_old_one_is_never_the_new_one():
    """A corrigendum already in the notice we read: its "in place of Rs. 1,80,000" was offered as the new EMD."""
    from app.services.corrigendum_apply import BY_KEY, read_value
    assert read_value(BY_KEY["emd_inr"], "EMD shall be read as Rs. 1,66,400 in place of Rs. 1,80,000", 166400.0) is None


@pytest.mark.asyncio
@pytest.mark.parametrize("listed", [[], [("Clause", EXTENDED)]])
async def test_changes_the_ai_did_not_list_are_found_by_rule(monkeypatch, listed):
    """"No specific changes could be identified" stood beside a new closing date and a new EMD."""
    from tests import test_corrigendum_apply as co
    text = f"CORRIGENDUM No. 1\n{EXTENDED}\n{EMD_NEW}"
    _, h, tid, _, _, n = await co.setup(monkeypatch, [co.change(*c) for c in listed], text=text)
    async with co.client() as c:
        rows = {r["field_key"]: r for r in (await c.get(f"/api/corrigendum/{tid}", headers=h)).json()}
        assert n == len(rows) == 2
        assert (rows["closing_at"]["new_display"], rows["closing_at"]["page_number"]) == ("28 Feb 2031, 15:00", 1)
        emd = rows["emd_inr"]
        assert (emd["old_display"], emd["new_display"], emd["updated_text"], emd["citation_status"]) == ("₹9 lakh", "₹1.8 lakh", EMD_NEW, "verified")
        await c.post(f"/api/corrigendum/{tid}/apply", headers=h, json={"change_ids": [r["id"] for r in rows.values()]})
        assert (await c.get(f"/api/tenders/{tid}", headers=h)).json()["emd_inr"] == 180000


@pytest.mark.asyncio
@pytest.mark.parametrize("text,count,note", [
    (f"CORRIGENDUM No. 1\n{EXTENDED}", 1, "Changes could not be detected in full"),
    ("CORRIGENDUM No. 1\nThe scope of clause 7 is amended.", 0, "Changes could not be detected (AI")])
async def test_an_unusable_answer_is_not_no_changes(monkeypatch, text, count, note):
    from app.core.database import db_session
    from app.models import TenderDocument
    from app.services import corrigendum_detector, ingestion
    from app.services.llm_router import LLMResponse, LLMRouter
    from tests import test_corrigendum_apply as co
    tenant, h, tid, doc, _, _ = await co.setup(monkeypatch, [], text=text)
    avoided = []

    async def junk(self, tier, messages, **kw):
        return LLMResponse(content="I could not do that", model_id=f"m{len(avoided)}", tier=tier, input_tokens=1, output_tokens=1, latency_ms=1, cost_inr=0.0)

    real = corrigendum_detector.without_model
    monkeypatch.setattr(corrigendum_detector, "without_model", lambda m: avoided.append(m) or real(m))
    monkeypatch.setattr(LLMRouter, "complete", junk)
    await ingestion._run_corrigendum_detection(tenant, tid, doc, text)
    assert avoided == [None, "m1", "m2"], "each try asks another model"
    async with db_session() as db:
        assert (await db.get(TenderDocument, doc)).processing_error.startswith(note)
    async with co.client() as c:
        assert len((await c.get(f"/api/corrigendum/{tid}", headers=h)).json()) == count


def _portal_sheet(*rows) -> bytes:
    wb = Workbook()
    for r in (["Sl. No.", "Item Description", "Quantity", "Units", "Estimated Rate", "RATE in Figures To be entered by the Bidder", "TOTAL AMOUNT"], *rows):
        wb.active.append(r)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


@pytest.mark.asyncio
async def test_the_filled_boq_never_lacks_a_rate_in_silence(cheap):
    """Two lots in two files: the download held the rates of one of them and called itself "your own BOQ with your rates"."""
    from openpyxl import load_workbook
    one, two = [1, "Cement concrete 1:2:4", 100, "cum", 6000], [1, "Steel reinforcement", 900, "kg", 80]
    shop, tid = await _shop_with_boq(("BOQ lot 1.xlsx", _portal_sheet(one)))

    async def price_and_download():
        items = (await shop.http.get(f"/api/boq/{tid}")).json()["items"]
        await shop.http.put(f"/api/boq/{tid}/rates", json={"rates": [{"item_id": i["id"], "quoted_rate": "10"} for i in items]})
        r = await shop.http.get(f"/api/boq/{tid}/export")
        values = [v for row in load_workbook(io.BytesIO(r.content)).worksheets[0].iter_rows(values_only=True) for v in row]
        return r.headers["X-Boq-File"], values

    kind, values = await price_and_download()
    assert kind == "original" and 10 in values
    await _add(shop, tid, "BOQ lot 2.xlsx", _portal_sheet(two))
    kind, values = await price_and_download()
    assert "Cement concrete 1:2:4" in values and "Steel reinforcement" in values, kind
    await _add(shop, tid, "new.xlsx", _portal_sheet([1, "Cement concrete 1:2:4", 100, "cum", 6100]), "boq")
    kind, values = await price_and_download()
    assert kind == "original" and 6100 in values, "the file that was replaced is not filled"
    await shop.http.aclose()


@pytest.mark.asyncio
async def test_ask_opens_the_corrigendum_for_a_value_it_changed(monkeypatch):
    """The new EMD was cited as page 1 of the notice, where the old one stands."""
    from app.core.database import db_session
    from app.models import Tender
    from app.services import ask
    from tests import test_corrigendum_apply as co
    _, h, tid, doc, _, _ = await co.setup(monkeypatch, [co.ALL[1]])
    async with co.client() as c:
        rows = [r for r in (await c.get(f"/api/corrigendum/{tid}", headers=h)).json() if r["field_key"] == "emd_inr"]
        await c.post(f"/api/corrigendum/{tid}/apply", headers=h, json={"change_ids": [rows[0]["id"]]})
    async with db_session() as db:
        source, = [s for s in await ask._fact_sources(db, await db.get(Tender, tid)) if s.text.startswith("EMD")]
        assert "4,50,000" in source.text and source.doc_id == str(doc)


@pytest.mark.asyncio
async def test_a_tender_can_be_deleted_while_its_bid_file_is_made(monkeypatch):
    """Delete hung until the drafts were written. The bid file nobody gets is not charged."""
    import asyncio

    from app.api import generation
    from app.models import Tenant
    from tests import test_bidpack_api as bp
    router = bp.Router()
    monkeypatch.setattr(generation, "get_llm_router", lambda: router)
    tenant, tid, h = await bp.setup()
    inner = router.generate
    async with bp.AsyncClient(transport=bp.ASGITransport(app=bp.app, raise_app_exceptions=False), base_url="http://t") as c:
        async def slow(prompt="", **kw):
            gone = await asyncio.wait_for(c.delete(f"/api/tenders/{tid}", headers=h), 10)
            assert gone.status_code == 200, gone.text
            return await inner(prompt, **kw)

        router.generate = slow
        assert (await c.post(f"/api/generation/{tid}/compile", json={"doc_type": "all"}, headers=h)).status_code >= 400
    async with bp.db_session() as db:
        assert (await db.get(Tenant, tenant)).credit_balance == 200


@pytest.mark.parametrize("text,old,new", [
    ("Performance security shall be read as 5% of the contract value in place of 3%", 3, 5),
    ("The Performance Bank Guarantee is revised from 10 % to 3 % of contract price", 10, 3),
    ("Security deposit of 2.5 per cent of the contract value shall be paid by the winner", None, 2.5),
    ("Performance security shall be 3% for works and 5% for goods", 10, None),
    ("Performance guarantee: 150% of the contract value", 3, None),
])
def test_a_new_performance_security_is_read(text, old, new):
    field = corrigendum_apply.field_of("Change", text)
    assert field.key == "pbg_percent" and corrigendum_apply.read_value(field, text, old) == new


@pytest.mark.parametrize("text", [
    "Additional performance security of 5% for bids below the estimate by more than 10%",
    "Performance security shall stay valid for 60 days beyond completion",
    "EMD shall be 2% of the estimated cost",
])
def test_other_securities_are_not_the_performance_security(text):
    field = corrigendum_apply.field_of("Change", text)
    assert field is None or field.key != "pbg_percent"


def test_a_typed_performance_security_is_a_percentage():
    field = corrigendum_apply.BY_KEY["pbg_percent"]
    assert corrigendum_apply.clean_value(field, "5") == 5 and corrigendum_apply.show(field, 5.0) == "5%"
    with pytest.raises(ValueError):
        corrigendum_apply.clean_value(field, "101")
