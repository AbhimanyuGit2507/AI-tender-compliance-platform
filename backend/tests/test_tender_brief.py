"""Free tender read: the Word brief a signed-in owner downloads, and the richer guest analysis."""
from __future__ import annotations

import io
import uuid

import pytest
from docx import Document
from httpx import ASGITransport, AsyncClient

from app.core.database import get_session_factory
from app.core.security import create_access_token, hash_password
from app.main import create_app
from app.models import Tender, Tenant, User
from app.services.tender_brief import build_brief_docx, normalise_read

app = create_app()
SUMMARY = {
    "source": "guest_trial", "summary": "Construction of a 30-bed hospital block.",
    "facts": {"authority": "PWD Bihar", "tender_ref": "PWD/2026/114", "closing_date": "2026-12-30",
              "estimated_value": 42500000, "emd_amount": 850000, "page_count": 64},
    "requirements": [{"text": "Average turnover of Rs 8 crore in the last 3 years", "page": 12},
                     {"text": "One similar work of Rs 17 crore", "page": 13}],
    "key_risks": ["Liquidated damages at 10 percent"],
}


def _text(blob: bytes) -> str:
    d = Document(io.BytesIO(blob))
    cells = [c.text for t in d.tables for r in t.rows for c in r.cells]
    return "\n".join([p.text for p in d.paragraphs] + cells)


def test_brief_contains_facts_requirements_pages_and_disclaimer():
    text = _text(build_brief_docx("Hospital block", SUMMARY))
    for want in ("Hospital block", "PWD Bihar", "PWD/2026/114", "30 Dec 2026", "8,50,000", "4,25,00,000",
                 "Average turnover of Rs 8 crore", "p. 12", "Liquidated damages", "preliminary"):
        assert want in text, want


def test_brief_handles_old_trial_rows_without_facts():
    old = {"source": "guest_trial", "summary": "Road work.", "key_requirements": ["Valid GST"], "key_risks": []}
    text = _text(build_brief_docx("Road", old))
    assert "Valid GST" in text and "Road work." in text


def test_normalise_read_drops_unusable_values():
    n = normalise_read({"authority": " ", "closing_date": "soon", "estimated_value": "abc", "emd_amount": "Rs 8,50,000",
                        "requirements": [{"text": "A", "page": "12"}, {"text": ""}, "B"]})
    assert n["facts"] == {"emd_amount": 850000}
    assert n["requirements"] == [{"text": "A", "page": 12}, {"text": "B", "page": None}]


async def _owner_with_tender(summary):
    tenant_id, user_id, tid = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    async with get_session_factory()() as db:
        db.add(Tenant(id=tenant_id, name="B Infra", plan_tier="free", credit_balance=0))
        await db.flush()
        db.add(User(id=user_id, tenant_id=tenant_id, email=f"b_{uuid.uuid4().hex[:8]}@example.in",
                    password_hash=hash_password("Password123!"), role="owner", is_anonymous=False))
        db.add(Tender(id=tid, tenant_id=tenant_id, title="Hospital block", status="trial", summary_jsonb=summary))
        await db.commit()
    return tid, {"Authorization": f"Bearer {create_access_token(user_id, tenant_id, 'owner')}"}


@pytest.mark.asyncio
async def test_brief_endpoint_owner_only_and_requires_a_read():
    tid, auth = await _owner_with_tender(SUMMARY)
    _, other = await _owner_with_tender(SUMMARY)
    empty_id, empty_auth = await _owner_with_tender(None)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        ok = await c.get(f"/api/tenders/{tid}/brief", headers=auth)
        assert ok.status_code == 200 and "wordprocessingml" in ok.headers["content-type"]
        assert "attachment" in ok.headers["content-disposition"] and ".docx" in ok.headers["content-disposition"]
        assert "PWD Bihar" in _text(ok.content)
        assert (await c.get(f"/api/tenders/{tid}/brief", headers=other)).status_code == 404
        assert (await c.get(f"/api/tenders/{tid}/brief")).status_code in (401, 403)
        assert (await c.get(f"/api/tenders/{empty_id}/brief", headers=empty_auth)).status_code == 404
