"""
Pydantic schemas for the NIT extractor's JSON (Phase-A subset of the 02 §3.4 models).

Rules:
- A field the NIT does not state is None. No invented defaults (never 120 days / 12 months / "Works" / "India").
- Numbers arriving as strings are read ("Rs. 1,000", "5%", "90 days") or become None; they never crash.
- A malformed top-level payload raises ExtractionSchemaError (the caller repairs once, then fails and refunds).
"""
from __future__ import annotations

import json
import re
from typing import Any, Literal

import structlog
from pydantic import BaseModel, ValidationError, field_validator

logger = structlog.get_logger(__name__)


class ExtractionSchemaError(ValueError):
    """The model's answer is not the JSON shape the extractor asked for."""


_NOT_FOUND = {"", "null", "none", "not found", "not_found", "not stated", "not specified", "n/a", "na", "-", "unknown"}
_ZERO_MONEY = {"nil", "zero", "exempt", "exempted", "free", "not applicable for mse"}
_NUM_RE = re.compile(r"\s*(?:rs\.?|inr|₹)?\s*(-?\d[\d,]*(?:\.\d+)?|\.\d+)\s*(?:%|/-|days?|months?|years?|yrs?)?\s*", re.I)


def _blank(v: Any) -> bool:
    return v is None or (isinstance(v, str) and v.strip().lower() in _NOT_FOUND)


def _number(v: Any) -> float | None:
    """Plain number from a number or a simple numeric string ("5%", "90 days", "1,000"); else None."""
    if _blank(v) or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        m = _NUM_RE.fullmatch(v)
        if m:
            try:
                return float(m.group(1).replace(",", ""))
            except ValueError:
                return None
    return None


def _money(v: Any) -> int | None:
    """Rupee integer from a number or an amount string ("Rs. 2,08,000/-", "₹1.35 Crore"); NIL/exempt -> 0."""
    if _blank(v) or isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return int(round(v)) if v >= 0 else None
    if isinstance(v, str):
        if v.strip().lower() in _ZERO_MONEY:
            return 0
        from app.services.money_parse import parse_inr
        return parse_inr(v)
    return None


class LegacyHeaderFacts(BaseModel):
    """Tender header facts (everything except the requirement list). Every field optional, default None."""

    title: str | None = None
    authority: str | None = None
    reference_no: str | None = None
    location: str | None = None
    tender_category: str | None = None
    closing_at: str | None = None
    publish_date: str | None = None
    pre_bid_meeting_date: str | None = None
    estimated_value_inr: int | None = None
    emd_inr: int | None = None
    tender_fee_inr: int | None = None
    # Amounts exactly as written in the NIT; when present they are parsed deterministically and win.
    estimated_value_text: str | None = None
    emd_text: str | None = None
    tender_fee_text: str | None = None
    tender_fee_display: str | None = None
    pbg_percent: float | None = None
    contract_period_years: float | None = None
    bid_validity_days: int | None = None
    defect_liability_months: int | None = None
    evaluation_type: str | None = None
    red_flag_count: int | None = None
    summary: str | None = None
    detailed_scope: str | None = None
    key_documents_required: list[str] | None = None
    red_flags: list[str] | None = None
    citations: dict | None = None

    @property
    def category(self) -> str | None:
        return self.tender_category

    @field_validator("title", "authority", "reference_no", "location", "tender_category", "closing_at",
                     "publish_date", "pre_bid_meeting_date", "tender_fee_display", "evaluation_type", "summary",
                     "detailed_scope", "estimated_value_text", "emd_text", "tender_fee_text", mode="before")
    @classmethod
    def _text(cls, v: Any) -> str | None:
        if _blank(v):
            return None
        if isinstance(v, (dict, list)):
            return None
        return str(v).strip() or None

    @field_validator("estimated_value_inr", "emd_inr", "tender_fee_inr", mode="before")
    @classmethod
    def _rupees(cls, v: Any) -> int | None:
        return _money(v)

    @field_validator("pbg_percent", "contract_period_years", mode="before")
    @classmethod
    def _float(cls, v: Any) -> float | None:
        return _number(v)

    @field_validator("bid_validity_days", "defect_liability_months", "red_flag_count", mode="before")
    @classmethod
    def _int(cls, v: Any) -> int | None:
        n = _number(v)
        return int(n) if n is not None and n >= 0 else None

    @field_validator("key_documents_required", "red_flags", mode="before")
    @classmethod
    def _str_list(cls, v: Any) -> list[str] | None:
        if not isinstance(v, list):
            return None
        return [str(x).strip() for x in v if not _blank(x) and not isinstance(x, (dict, list))]

    @field_validator("citations", mode="before")
    @classmethod
    def _dict(cls, v: Any) -> dict | None:
        return v if isinstance(v, dict) else None

    def model_post_init(self, __context: Any) -> None:
        from app.services.money_parse import parse_inr
        for text_field, inr_field in (("estimated_value_text", "estimated_value_inr"), ("emd_text", "emd_inr"),
                                      ("tender_fee_text", "tender_fee_inr")):
            text = getattr(self, text_field)
            if not text:
                continue
            parsed = 0 if text.strip().lower() in _ZERO_MONEY else parse_inr(text)
            if parsed is not None and not _broken_figure(text, getattr(self, inr_field), parsed):
                setattr(self, inr_field, parsed)


def _broken_figure(text: str, said: int | None, parsed: int) -> bool:
    """"Rs. 2 40 000" parses as 2, while the model read 2,40,000 from the same digits: then its number is the right one."""
    from app.services.money_parse import digits_of
    return bool(said and parsed < said and said >= 1000 and re.search(rf"(?<!\d){said}(?!\d)", digits_of(text)))


_CATEGORY_MAP = {
    "financial": "financial", "finance": "financial", "turnover": "financial",
    "experience": "experience", "similar_work": "experience",
    "technical": "technical", "personnel": "technical", "machinery": "technical", "equipment": "technical",
    "legal": "legal", "registration": "legal", "statutory": "legal",
    "document": "document", "documents": "document", "certificate": "document", "certification": "document",
}
_COMPARATOR_MAP = {
    "gte": ">=", ">=": ">=", "min": ">=", "minimum": ">=", "gt": ">", ">": ">",
    "lte": "<=", "<=": "<=", "max": "<=", "maximum": "<=", "lt": "<", "<": "<",
    "eq": "==", "==": "==", "=": "==",
    "exists": "exists", "contains": "exists", "date_valid": "exists",
}


class LegacyRequirement(BaseModel):
    """One qualification requirement, quoted verbatim from the NIT."""

    category: Literal["financial", "experience", "technical", "legal", "document", "other"] = "other"
    title: str
    exact_snippet: str
    page_number: int | None = None
    comparator: Literal[">=", ">", "<=", "<", "==", "exists"] | None = None
    # Monetary threshold in rupees (never crores / lakhs).
    numeric_value_inr: int | None = None
    # The amount exactly as written in the NIT ("Rs. 15.00 Crore"); parsed deterministically when present.
    amount_text: str | None = None
    # Non-monetary threshold (percent / count / years) and its unit.
    numeric_value: float | None = None
    unit: str | None = None
    is_mandatory: bool = True
    clause_ref: str | None = None
    # The clause in English, when the notice is in another language (services/language_read.py)
    meaning_en: str | None = None

    @field_validator("category", mode="before")
    @classmethod
    def _category(cls, v: Any) -> str:
        return _CATEGORY_MAP.get(str(v or "").strip().lower(), "other")

    @field_validator("title", "exact_snippet", mode="before")
    @classmethod
    def _required_text(cls, v: Any) -> str:
        if _blank(v) or isinstance(v, (dict, list)):
            raise ValueError("required")
        return str(v).strip()

    @field_validator("clause_ref", "amount_text", "unit", "meaning_en", mode="before")
    @classmethod
    def _opt_text(cls, v: Any) -> str | None:
        return None if _blank(v) or isinstance(v, (dict, list)) else str(v).strip()

    @field_validator("page_number", mode="before")
    @classmethod
    def _page(cls, v: Any) -> int | None:
        n = _number(v)
        return int(n) if n is not None and n >= 1 else None

    @field_validator("comparator", mode="before")
    @classmethod
    def _comparator(cls, v: Any) -> str | None:
        return None if _blank(v) else _COMPARATOR_MAP.get(str(v).strip().lower())

    @field_validator("numeric_value_inr", mode="before")
    @classmethod
    def _rupees(cls, v: Any) -> int | None:
        return _money(v)

    @field_validator("numeric_value", mode="before")
    @classmethod
    def _num(cls, v: Any) -> float | None:
        return _number(v)

    @field_validator("is_mandatory", mode="before")
    @classmethod
    def _bool(cls, v: Any) -> bool:
        if isinstance(v, str):
            return v.strip().lower() not in ("false", "no", "0", "optional")
        return True if v is None else bool(v)

    def model_post_init(self, __context: Any) -> None:
        # The amount as written wins over the model's arithmetic ("15 Crore" -> 15,00,00,000).
        if self.amount_text:
            from app.services.money_parse import parse_inr
            parsed = parse_inr(self.amount_text)
            if parsed is not None and not _broken_figure(self.amount_text, self.numeric_value_inr, parsed):
                self.numeric_value_inr = parsed


def _load_object(raw: str) -> dict:
    if not isinstance(raw, str) or not raw.strip():
        raise ExtractionSchemaError("empty answer")
    text = raw.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        raise ExtractionSchemaError("no JSON object in the answer")
    candidate = text[start:end + 1]
    try:
        data = json.loads(candidate)
    except json.JSONDecodeError:
        # Only a trailing comma is repaired; an unterminated array/object is never "closed" (it may be truncated).
        try:
            data = json.loads(re.sub(r",\s*([\]}])", r"\1", candidate))
        except json.JSONDecodeError as e:
            raise ExtractionSchemaError(f"invalid JSON: {e.msg} at char {e.pos}") from e
    if not isinstance(data, dict):
        raise ExtractionSchemaError("the answer must be a JSON object")
    return data


def parse_header(raw: str) -> LegacyHeaderFacts:
    data = _load_object(raw)
    data.pop("raw_requirements", None)
    try:
        return LegacyHeaderFacts.model_validate(data)
    except ValidationError as e:  # pragma: no cover - validators coerce instead of raising
        raise ExtractionSchemaError(str(e)) from e


def _requirements_from(data: dict) -> list[LegacyRequirement]:
    items = data.get("raw_requirements")
    if not isinstance(items, list):
        raise ExtractionSchemaError('"raw_requirements" must be a JSON list')
    out: list[LegacyRequirement] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            out.append(LegacyRequirement.model_validate(item))
        except ValidationError as e:
            # A requirement without a verbatim quote cannot be checked against the NIT: drop it, never invent one.
            logger.warning("requirement_dropped_invalid", title=str(item.get("title"))[:80], error=str(e)[:200])
    return out


def parse_requirements(raw: str) -> list[LegacyRequirement]:
    return _requirements_from(_load_object(raw))


def parse_extraction(raw: str) -> tuple[LegacyHeaderFacts, list[LegacyRequirement]]:
    data = _load_object(raw)
    reqs = _requirements_from(data) if "raw_requirements" in data else []
    data.pop("raw_requirements", None)
    return LegacyHeaderFacts.model_validate(data), reqs
