"""Bid validity in generated letters comes from the NIT, never an invented 120 days."""
import uuid

from app.models.models import Tender
from app.services.bid_compiler import BidCompilerService as BidCompiler


def _compiler(summary):
    t = Tender(id=uuid.uuid4(), tenant_id=uuid.uuid4(), title="Dispensary", reference_no="R1",
               authority="CPWD", summary_jsonb=summary)
    return BidCompiler(t.tenant_id, t)


def test_cover_letter_uses_nit_bid_validity():
    text = _compiler({"bid_validity_days": 180}).generate_cover_letter("ACME", "A. Kumar", "Delhi")
    assert "180 days" in text and "120 days" not in text


def test_validity_declaration_without_nit_value_defers_to_tender():
    text = _compiler({}).generate_bid_validity_declaration("ACME")
    assert "120 days" not in text
    assert "stipulated in the tender documents" in text
