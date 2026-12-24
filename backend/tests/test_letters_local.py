"""Our four letters in Hindi, Marathi and Gujarati say what the English ones say, with the same facts and the same blanks."""
import re

import pytest

from app.services.bidpack import forms, forms_local
from app.services.bidpack.blocks import blanks_in, blocks_text, iter_runs
from app.services.bidpack.fields import Profile
from app.services.bidpack.fill import Filler
from app.services.bidpack.forms import FormContext
from app.services.languages import LANGUAGES, _script_letters
from tests.test_bidpack_api import client, router, setup  # noqa: F401

VALUES = {"company_name": "Shree Balaji Infra Pvt Ltd", "signatory_name": "Ramesh Patil", "tender_ref": "PWD/12/2026", "tender_title": "Road work",
          "authority": "Executive Engineer", "emd_amount": "12,40,000", "bid_validity_days": "120"}


def ctx(**kw):
    return FormContext(**{"covers": 2, "corrigenda": ["corrigendum-1.pdf"], "validity": {"days": 120, "since": "the date of opening"}, **kw})


def filler(form, values=VALUES):
    return Filler(form, dict(values), {}, Profile())


def test_every_language_has_every_text_with_the_same_slots():
    slots = {lang: {k: sorted(re.findall(r"\{\w+\}", v)) for k, v in texts.items()} for lang, texts in forms_local.TEXT.items()}
    assert set(slots) == set(forms_local.LETTER_LANGUAGES) and slots["hi"] == slots["mr"] == slots["gu"]
    for lang, texts in forms_local.TEXT.items():
        for key, text in texts.items():
            assert not re.search(r"\}\W*।", text), (lang, key)  # the PDF has no "।" beside Latin letters
            assert set(_script_letters(text)) <= {LANGUAGES[lang].base}, (lang, key)


@pytest.mark.parametrize("stamp", [False, True])
@pytest.mark.parametrize("years", [None, 3])
@pytest.mark.parametrize("lang", forms_local.LETTER_LANGUAGES)
@pytest.mark.parametrize("form", list(forms_local.LETTERS))
def test_same_facts_and_same_blanks_as_in_english(form, lang, years, stamp):
    c = ctx(stamp_paper=stamp, debar_years=years)
    english, local = forms.SPEC[form].build(filler(form), c), forms_local.build(form, lang, filler(form), c)
    keys = lambda blocks: {r["key"] for r in iter_runs(blocks) if r.get("key")}  # noqa: E731
    assert keys(local) == keys(english)
    assert {b["key"] for b in blanks_in(local)} == {b["key"] for b in blanks_in(english)}
    text = blocks_text(local)
    assert "{" not in text and ("corrigendum-1.pdf" in text) == (form == "cover_letter")
    if years and form == "non_blacklisting":
        assert "3" in text


def test_emd_and_validity_are_said_only_as_known():
    said = lambda c, values=VALUES: blocks_text(forms_local.build("cover_letter", "mr", filler("cover_letter", values), c))  # noqa: E731
    paid = said(ctx(emd_parts=[{"mode": "dd", "amount": 1240000, "ref": "DD-778", "date": "02-12-2026", "bank": "SBI"}]))
    assert "रु. 12,40,000 डिमांड ड्राफ्ट क्रमांक DD-778, दिनांक 02-12-2026, SBI द्वारे" in paid
    assert "DPIIT" in said(ctx(emd_claim="startup")) and "उद्यम" in said(ctx(emd_claim="mse"))
    assert "12,40,000" not in said(ctx(emd_claim="mse"))
    assert "निविदेत नमूद केल्याप्रमाणे 120 दिवस" in said(ctx())
    none = {k: v for k, v in VALUES.items() if k != "bid_validity_days"}
    assert "निश्चित केलेला कालावधी" in said(ctx(validity=None), none) and "3 months" in said(ctx(validity={"months": "3 months"}), none)


@pytest.mark.asyncio
async def test_the_bidder_chooses_and_english_stays_the_default(router):  # noqa: F811
    tenant, tid, h = await setup()
    base = f"/api/generation/{tid}"
    async with client() as c:
        await c.post(f"{base}/compile", json={"doc_type": "all"}, headers=h)
        before = (await c.get(f"{base}/pack", headers=h)).json()
        assert before["options"]["letter_language"] == "en"
        p = (await c.put(f"{base}/pack", json={"letter_language": "gu"}, headers=h)).json()
        letter = next(x for x in p["items"] if x["id"] == "cover_letter")
        assert p["options"]["letter_language"] == "gu" and "Our wording in Gujarati" in letter["note"]
        assert p["stale"] == [] and p["blank_count"] == before["blank_count"] and len(p["items"]) == len(before["items"])
        for fmt, start in (("docx", b"PK"), ("pdf", b"%PDF")):
            r = await c.get(f"{base}/pack/items/cover_letter/file?format={fmt}", headers=h)
            assert r.status_code == 200 and r.content.startswith(start)
        assert (await c.put(f"{base}/pack", json={"letter_language": "ta"}, headers=h)).status_code == 422
        await c.post(f"{base}/compile", json={"doc_type": "all"}, headers=h)
        assert (await c.get(f"{base}/pack", headers=h)).json()["options"]["letter_language"] == "gu"  # kept when the file is made again
        back = (await c.put(f"{base}/pack", json={"letter_language": "en"}, headers=h)).json()
        assert next(x for x in back["items"] if x["id"] == "cover_letter") == next(x for x in before["items"] if x["id"] == "cover_letter")


GUJARATI = [("ઇજારદારે બ્લેકલિસ્ટ ન હોવાનું સોગંદનામું રૂ. ૩૦૦ ના સ્ટેમ્પ પેપર પર ટેન્ડર સાથે રજૂ કરવાનું રહેશે.",
             "The bidder must submit with the tender an affidavit on Rs. 300 non-judicial stamp paper that the firm is not blacklisted."),
            ("ટેન્ડર સાથે પાન કાર્ડ અને જીએસટી પ્રમાણપત્રની નકલ જોડવી.", "The bidder must enclose with the tender copies of the PAN card and the GST registration certificate.")]


def test_papers_asked_for_in_gujarati_are_found_through_their_english_meaning():
    from types import SimpleNamespace as N
    from app.services.bidpack import pack
    from app.services.bidpack.annexures import DocPages

    def sources(meanings):
        reqs = [N(meaning_en=en if meanings else None, page_number=1, citation_status="verified", source_doc_id="d1", exact_snippet=gu, title="", category="legal", clause_ref=None,
                  is_mandatory=True, is_superseded=False, id=n) for n, (gu, en) in enumerate(GUJARATI)]
        tender = N(summary_jsonb={}, evaluation_type=None, title="Road", reference_no="1", authority="BMC", emd_inr=None, closing_at=None, estimated_value_inr=None, id="t", emd_display=None,
                   contract_period_years=None, portal=None, source_url=None, created_at=None)
        return pack.build_sources(pack.Inputs(tender, "Shree", requirements=reqs), [DocPages("d1", "nit.pdf", ["\n".join(gu for gu, _ in GUJARATI)])])

    without, found = sources(False), sources(True)
    assert "non_blacklisting" not in without["asked"]
    hit = found["asked"]["non_blacklisting"]
    assert hit["stamp_paper"] and hit["quote"] == GUJARATI[0][0] and hit["page"] == 1  # the tender's own words are cited
    assert {"pan", "gst"} <= {p["spec"] for p in found["papers"]} and not {"pan", "gst"} & {p["spec"] for p in without["papers"]}
