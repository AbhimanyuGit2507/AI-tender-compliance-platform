"""The rejection shield: each reason for rejection found from facts, with the tender line; ready only with no blocker."""
from datetime import date, datetime
from types import SimpleNamespace as N
from uuid import uuid4

import pytest

from app.services.bidpack import pack, shield
from app.services.bidpack.annexures import DocPages
from tests.bidpack_fixtures import TENDER_NO, WORK, page_texts, tender_pdf

NOW = datetime(2026, 12, 23, 10)


def fact(key, raw=None, num=None, payload=None, cat="registration"):
    return N(id=uuid4(), fact_category=cat, fact_key=key, raw_value=raw, numeric_value=num, json_payload=payload, verification_status="verified", valid_until=None)


def emd(**kw):
    base = dict(id=uuid4(), kind="emd", mode="dd", amount_inr=1240000, reference_no="445566", bank="SBI", issued_on=date(2026, 12, 15), expires_on=date(2027, 7, 30), status="active",
                created_at=NOW)
    return N(**(base | kw))


def upload(name="scan.pdf", item=None, cover=2, text="signed", size=1000, pages=1):
    return N(id=uuid4(), item_id=item, cover_no=cover, filename=name, size_bytes=size, page_count=pages, text_content=text, created_at=NOW)


@pytest.fixture(scope="module")
def sources():
    pdf = tender_pdf()
    return pack.build_sources(inputs(), [DocPages("d1", "nit.pdf", page_texts(pdf), pdf)])


def inputs(**kw):
    tender = N(id=uuid4(), title=WORK, reference_no=TENDER_NO, authority="PWD Nagpur", closing_at=datetime(2027, 1, 10, 15), estimated_value_inr=124000000, emd_inr=1240000,
               contract_period_years=1.5, evaluation_type=None, summary_jsonb={"bid_validity_days": 120})
    for k in ("closing_at",):
        if k in kw:
            setattr(tender, k, kw.pop(k))
    facts = [fact("pan", "AAPFU0939F"), fact("gstin", "27AAPFU0939F1ZV")]
    return pack.Inputs(tender, "Shree Balaji Infra Pvt Ltd", **({"facts": facts} | kw))


def run(i, src, answers=None, options=None, pricing=None, stale=()):
    items, price = pack.assemble(i, src, answers or {}, options or {}, pricing or {})
    return {c.id: c for c in shield.run_checks(i, src, items, price, answers or {}, list(stale), NOW, options)}, items


def test_blanks_missing_papers_and_outside_signatures_block(sources):
    c, items = run(inputs(), sources, {f"turnover.fy{y}": "90000000" for y in (2024, 2025, 2026)})
    assert c["blanks"].severity == "blocker" and c["missing.doc-pan"].severity == "blocker" and c["missing.doc-pan"].citation["page"] == 2
    assert c["third_party.annexure-ii"].title.endswith("needs your CA") and "UDIN" in c["third_party.annexure-ii"].how_to_fix
    assert not shield.ready(list(c.values()))
    states = {x.id: x.state for x in items}
    assert states["annexure-v"] == "after_award" and "turnover" not in states, "the tender's own turnover form is used, not ours"


def test_emd_amount_validity_and_name(sources):
    ok, _ = run(inputs(instruments=[emd()], files=[upload(item="emd", cover=1)]), sources)
    # 120 days of bid validity + 45 days, from 10 Jan 2027
    assert "emd_validity" not in ok and "emd_amount" not in ok and "Executive Engineer" in ok["emd_beneficiary"].detail
    short, _ = run(inputs(instruments=[emd(amount_inr=1000000, expires_on=date(2027, 6, 1))]), sources)
    assert short["emd_amount"].severity == "blocker" and short["emd_validity"].severity == "blocker" and "24 Jun 2027" in short["emd_validity"].detail
    assert short["emd_validity"].citation["quote"].startswith("The EMD shall remain valid")
    none, _ = run(inputs(), sources)
    assert none["emd"].severity == "blocker"


def test_exemption_must_be_real(sources):
    c, _ = run(inputs(instruments=[emd(mode="exempt")]), sources)
    assert c["emd_exemption"].severity == "blocker"


def test_price_in_the_technical_cover_blocks_but_ordinary_amounts_do_not(sources):
    boq = [N(id=uuid4(), item_no="1", description="x", unit="cum", quantity=1000, estimated_rate=100000, quoted_rate=None, amount=100000000, is_modified_by_corrigendum=False)]
    price = {"basis": "percentage", "percent": "7", "direction": "below"}
    c, _ = run(inputs(boq=boq, files=[upload(text="Turnover Rs. 9,80,00,000. EMD Rs. 12,40,000")]), sources, pricing=price)
    assert c["price_leak"].severity == "ok"
    leak = upload(text="Total 9,30,00,000.00")
    c, _ = run(inputs(boq=boq, files=[leak]), sources, pricing=price)
    assert c[f"price_leak.file-{leak.id}"].severity == "blocker"
    wrong = upload(name="BOQ_final.pdf")
    c, _ = run(inputs(files=[wrong]), sources)
    assert c[f"price_file.{wrong.id}"].severity == "blocker"
    c, _ = run(inputs(files=[upload(name="BOQ_final.pdf", cover=3)]), sources)
    assert not any(k.startswith("price_file") for k in c)


def test_portal_limits_come_from_the_tender(sources):
    big, word = upload(size=6 * 1048576), upload(name="letter.docx")
    c, _ = run(inputs(files=[big, word, locked := upload(pages=0)]), sources)
    assert c[f"file_size.{big.id}"].severity == "blocker" and c[f"file_size.{big.id}"].citation["page"] == 3
    assert c[f"file_type.{word.id}"].severity == "blocker" and c[f"file_unreadable.{locked.id}"].severity == "blocker"


def test_expired_and_expiring_documents(sources):
    def doc(expiry):
        return N(id=uuid4(), doc_type="gst_cert", filename="gst.pdf", storage_key="k", expiry_date=expiry, created_at=NOW, extracted_text="", extracted_facts_jsonb={})
    d = doc(datetime(2027, 1, 1))
    assert run(inputs(company_docs=[d]), sources)[0][f"expired.{d.id}"].severity == "blocker"
    d = doc(datetime(2027, 3, 1))
    assert run(inputs(company_docs=[d]), sources)[0][f"expiring.{d.id}"].severity == "warning"


def test_identity_mismatch(sources):
    assert run(inputs(), sources)[0]["identity"].severity == "ok"
    assert run(inputs(), sources, {"pan": "AABCS1234K"})[0]["pan_gstin"].severity == "blocker"
    assert run(inputs(), sources, {"gstin": "27AAPFU0939F1ZX"})[0]["gstin_format"].severity == "blocker"
    d = N(id=uuid4(), doc_type="pan_card", filename="pan.pdf", storage_key="k", expiry_date=None, created_at=NOW, extracted_text="INCOME TAX AABCS1234K", extracted_facts_jsonb={"company_name": "Other Firm"})
    c, _ = run(inputs(company_docs=[d]), sources, {})
    assert c[f"name.{d.id}"].severity == "warning"


def test_deadline_and_out_of_date_pack(sources):
    assert run(inputs(closing_at=datetime(2026, 12, 22, 15)), sources)[0]["deadline"].severity == "blocker"
    assert run(inputs(closing_at=datetime(2026, 12, 23)), sources)[0]["deadline"].severity == "warning", "a date without a time is open the whole day"
    assert run(inputs(), sources, stale=["A corrigendum changed the tender"])[0]["stale"].severity == "blocker"


def test_ready_when_everything_is_done(sources):
    i = inputs(instruments=[emd()])
    _, items = run(i, sources)
    i.files = [upload(item=x.id, cover=x.cover) for x in items if x.state != "after_award"]
    c, items = run(i, sources)
    assert not any(x.severity == "blocker" for x in c.values())
    assert not shield.ready(list(c.values())) and c["dsc"].holds, "what we cannot see is asked, not assumed"
    c, items = run(i, sources, options={"checked": {x.id: {"mark": x.mark} for x in c.values() if x.settle}})
    assert shield.ready(list(c.values())), [x.title for x in c.values() if x.holds]
    assert all(f["severity"] in ("critical", "warning") for f in shield.legacy_findings(list(c.values())))


def test_a_done_mark_is_lost_when_the_words_change(sources):
    i, answers = inputs(), {"tender_portal": "mahatenders.gov.in"}
    items, _ = pack.assemble(i, sources, answers, {}, {})
    letter = next(x for x in items if x.id == "annexure-i")
    marks = {"signed_off": {"annexure-i": {"digest": pack.content_digest(letter)}}}
    get = lambda a: next(x for x in pack.assemble(i, sources, a, marks, {})[0] if x.id == "annexure-i")  # noqa: E731
    assert get(answers).signed_off is True
    assert get({"tender_portal": "other.gov.in"}).signed_off is False


def test_answers_to_numbered_blanks_do_not_move_to_another_blank(sources):
    items, _ = pack.assemble(inputs(), sources, {}, {}, {})
    assert pack.keep_matching_answers({"annexure-i.b1": "x", "place": "Nagpur"}, {"annexure-i.b1": "Old label"}, items) == {"place": "Nagpur"}


def test_waiting_corrigendum_blocks_and_our_verdict_is_repeated(sources):
    change = lambda status: N(id=uuid4(), status=status, new_value_jsonb=None, field_name="x", updated_text="y")  # noqa: E731
    c, _ = run(inputs(changes=[change("pending"), change("applied")], verdict="NOT_ELIGIBLE"), sources)
    assert c["corrigendum_pending"].severity == "blocker" and c["corrigendum_pending"].title.startswith("1 corrigendum change ")
    assert c["not_eligible"].severity == "warning"
    clear, _ = run(inputs(changes=[change("applied")], verdict="ELIGIBLE"), sources)
    assert "corrigendum_pending" not in clear and "not_eligible" not in clear
