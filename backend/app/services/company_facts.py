"""
Company details read from uploaded documents. Nothing read by a model becomes a company fact until the user confirms it:
it waits as a proposal (fact_category "pending"), with the line of the document it came from and what is still missing.
A value that is not in the document's text is dropped, never filled in.
"""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CompanyDocument, CompanyFact
from app.services import credentials
from app.services.clause_text import find_dates, fmt_inr, fy_label, squash
from app.services.company_profile import PENDING, UDYAM_RE, is_unconfirmed
from app.services.credits import lock_tenant
from app.services.money_parse import find_amounts

GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
READ_STATUSES = ("needs_confirmation", "unverified")


def valid_gstin(g: str) -> bool:
    """The last character of a GSTIN is a checksum of the first fourteen."""
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    if not GSTIN_RE.fullmatch(g):
        return False
    total = 0
    for n, c in enumerate(g[:14]):
        v = chars.index(c) * (2 if n % 2 else 1)
        total += v // 36 + v % 36
    return chars[(36 - total % 36) % 36] == g[14]

DOC_PROMPT = """Extract company details from this Indian company document ({doc_type}).
Copy only what is written in the text. Use null for anything the text does not state. Never estimate a year, date or amount.
Amounts in rupees (convert crore / lakh / "Rs. in lakhs" tables). A financial year is given by the year it ends in: 2024-25 is 2025.
Return strictly JSON with optional keys:
{{
  "summary": "1 concise sentence on what this document certifies",
  "company_name": string or null,
  "gstin": string or null,
  "pan": string or null,
  "msme_reg_no": string or null,
  "msme_category": "Micro" | "Small" | "Medium" | null,
  "msme_activity": "manufacturing" | "services" | "trading" | null,
  "address": string or null (the company's own registered or principal address),
  "signatory_name": string or null (who signs for the company itself; never the officer, banker or accountant who issued this paper),
  "turnover_years": [{{"year": integer or null, "value_inr": number}}],
  "net_worth_inr": number or null,
  "solvency_inr": number or null,
  "solvency_issued_on": "YYYY-MM-DD" or null,
  "projects": [{{"name": string, "client": string or null, "value_inr": number or null, "completion_date": "YYYY-MM-DD" or null,
                "completion_year": integer or null}}]  (client: the department or company the work was done for, usually the office that issued
                the certificate. value_inr: the value of the work done or the final bill when stated, otherwise the contract value),
  "certificate_name": string or null (with its standard, class and authority, e.g. "ISO 9001:2015"),
  "issuer": string or null,
  "valid_until": "YYYY-MM-DD" or null
}}

TEXT:
{text}"""


# ── Checking a value against the text ────────────────────────────────

_NUMBER_RE = re.compile(r"(?<![\w.,])\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|(?<![\w.,])\d+(?:\.\d+)?")


def _line_at(text: str, pos: int) -> str:
    start = text.rfind("\n", 0, pos) + 1
    end = text.find("\n", pos)
    line = squash(text[start:end if end != -1 else len(text)])
    return line if len(line) <= 240 else squash(text[max(start, pos - 110):pos + 110])


def grounded_amount(value: Any, text: str) -> tuple[float | None, str | None]:
    """(rupees, the line it is on) when the figure is in the text, in rupees, lakh or crore; (None, None) otherwise."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return None, None
    if v <= 0:
        return None, None
    stated = find_amounts(text)
    if v < 50_000:      # the model answered "4.85" for "4.85 crore": take the rupee figure the text gives, if there is one
        same = {a for a in stated if abs(a / 1e7 - v) < 1e-6 or abs(a / 1e5 - v) < 1e-6}
        if len(same) != 1:
            return None, None
        v = float(same.pop())
    lakh_table = re.search(r"(?:in|₹|rs\.?)\s*(?:in\s+)?(?:lakhs?|lacs?|crores?|cr\b|thousands?)", text, re.I)
    for m in _NUMBER_RE.finditer(text):
        n = float(m.group(0).replace(",", ""))
        near = text[m.end():m.end() + 14].lower()
        for scale, word in ((1, None), (1e7, r"\s*(?:/-)?\s*(?:cr|करोड)"), (1e5, r"\s*(?:la[ck]|लाख)"), (1e3, r"\s*thousand")):
            if abs(n * scale - v) <= max(1.0, v * 0.0005) and (word is None or re.match(word, near) or lakh_table):
                return v, _line_at(text, m.start())
    return None, None


def grounded_day(value: Any, text: str) -> date | None:
    wanted = find_dates(str(value or ""))
    return wanted[0].date() if wanted and any(d.date() == wanted[0].date() for d in find_dates(text)) else None


def _grounded_year(value: Any, text: str, financial: bool = False) -> int | None:
    try:
        y = int(value)
    except (TypeError, ValueError):
        return None
    if not 1980 <= y <= date.today().year + 1:
        return None
    shown = (str(y), rf"{y - 1}\s*[-–/]\s*{str(y)[-2:]}") if financial else (str(y),)
    return y if any(re.search(rf"(?<!\d){p}(?!\d)", text) for p in shown) else None


def _named(value: Any, text: str) -> str | None:
    """A name the model gave, only when most of its words are in the text."""
    name = squash(str(value or ""))[:120]
    words = [w for w in re.findall(r"\w+", name.lower()) if len(w) > 2]
    have = set(re.findall(r"\w+", text.lower()))
    return name if words and sum(w in have for w in words) / len(words) >= 0.7 else None


# ── Reading ──────────────────────────────────────────────────────────

def read_plain(text: str, doc_type: str) -> dict[str, Any]:
    """What can be read without a model: registration numbers and an amount next to its own word."""
    out: dict[str, Any] = {}
    if m := GSTIN_RE.search(text):
        out["gstin"] = m.group(0)
    if m := PAN_RE.search(text):
        out["pan"] = m.group(0)
    if m := UDYAM_RE.search(text):
        out["msme_reg_no"] = m.group(0).upper()
    amount = r"[^\d\n]{0,40}([\d\.,]*\d)\s*(crore|cr|lakh|lac)\b"
    words = [("turnover_inr", r"(?:turnover|gross\s*receipts)"), ("solvency_inr", r"solven(?:cy|t)"), ("net_worth_inr", r"net\s*worth")]
    if doc_type in ("work_order", "completion_cert", "similar_work_summary"):
        words.append(("project_value_inr", r"(?:contract|work|completion|award|order)\s*(?:value|cost|amount)"))
    for key, word in words:
        if m := re.search(word + amount, text, re.I):
            try:
                out[key] = float(m.group(1).replace(",", "")) * (1e7 if m.group(2).lower().startswith("cr") else 1e5)
            except ValueError:
                pass
    return out


def _proposal(category: str, key: str, *, raw: str | None = None, num: float | None = None, payload: dict | None = None,
              valid_until: date | None = None, missing: list[str] | None = None, quote: str | None = None) -> dict[str, Any]:
    return {"target": {"category": category, "key": key, "raw": raw, "num": num, "payload": payload,
                       "valid_until": valid_until.isoformat() if valid_until else None},
            "missing": missing or [], "quote": quote}


# As the company form lists them; "limited liability" is looked for before "limited".
_BUSINESS = ((r"proprietor", "Proprietorship"), (r"limited\s*liability|\bllp\b", "LLP"), (r"partnership", "Partnership firm"),
             (r"private\s*limited|pvt", "Private limited company"), (r"public\s*limited", "Public limited company"),
             (r"co-?operative|society", "Cooperative society"))
_ISSUED_BY_OTHERS = ("solvency_cert", "ca_turnover_cert", "net_worth_cert", "completion_cert", "work_order", "contractor_license", "iso_cert",
                     "msme_udyam", "audited_balance_sheet", "epf_esic")


def proposals(found: dict[str, Any], text: str, *, category: str, doc_type: str) -> list[dict[str, Any]]:
    """Checked proposals from what was read. Values absent from the text come out empty and listed in `missing`."""
    out: list[dict[str, Any]] = []
    upper = text.upper()
    for key, field_, rx in (("gstin", "gstin", GSTIN_RE), ("pan", "pan", PAN_RE)):
        v = str(found.get(field_) or "").upper().strip()
        if rx.fullmatch(v) and v in upper:
            out.append(_proposal("registration", key, raw=v, quote=_line_at(upper, upper.index(v))))
    if [p["target"]["key"] for p in out] == ["gstin"] and valid_gstin(out[0]["target"]["raw"]):  # a GSTIN carries its owner's PAN
        out.append(_proposal("registration", "pan", raw=out[0]["target"]["raw"][2:12], quote=out[0]["quote"]))
    v = str(found.get("msme_reg_no") or "").upper().strip()
    if UDYAM_RE.fullmatch(v) and v in upper:
        cat = re.search(r"\b(micro|small|medium)\b", str(found.get("msme_category") or ""), re.I)
        act = str(found.get("msme_activity") or "").lower()
        act_words = {"manufacturing": r"manufactur", "services": r"service", "trading": r"trad(?:ing|er)"}
        payload = {
            "msme_category": cat.group(1).title() if cat and re.search(rf"\b{cat.group(1)}\b", text, re.I) else None,
            "activity": act if act in act_words and re.search(act_words[act], text, re.I) else None}
        out.append(_proposal("registration", "udyam", raw=v, payload=payload, quote=_line_at(upper, upper.index(v)),
                             missing=[k for k in ("msme_category", "activity") if not payload[k]]))
    # A certificate is signed by the bank, the accountant or the department, not by the company.
    if doc_type not in _ISSUED_BY_OTHERS and (name := _named(found.get("signatory_name"), text)):
        out.append(_proposal("registration", "signatory_name", raw=name))

    if doc_type in ("gst_cert", "incorporation_cert", "msme_udyam"):
        address = squash(str(found.get("address") or ""))[:300]
        words, have = re.findall(r"\w+", address.lower()), set(re.findall(r"\w+", text.lower()))
        if len(words) >= 4 and sum(w in have for w in words) / len(words) >= 0.9:
            out.append(_proposal("registration", "location", raw=address))
        if m := re.search(r"(?:constitution\s*of\s*business|type\s*of\s*organi[sz]ation)\W{0,5}([^\n]{3,60}|\n[^\n]{3,60})", text, re.I):
            if kind := next((v for rx, v in _BUSINESS if re.search(rx, m.group(1), re.I)), None):
                out.append(_proposal("registration", "business_type", raw=kind, quote=squash(m.group(0))))

    turnovers = found.get("turnover_years") if isinstance(found.get("turnover_years"), list) else []
    if not turnovers and found.get("turnover_inr"):
        turnovers = [{"value_inr": found["turnover_inr"]}]
    for t in turnovers[:10]:
        value, quote = grounded_amount(t.get("value_inr"), text) if isinstance(t, dict) else (None, None)
        if value is None:
            continue
        year = _grounded_year(t.get("year"), text, financial=True)
        out.append(_proposal("financial", f"turnover_fy{year}" if year else "turnover", num=value, payload={"year": year, "value_inr": value},
                             raw=f"Turnover {fy_label(year)}: {fmt_inr(value)}" if year else None, quote=quote, missing=[] if year else ["year"]))
    for key in ("net_worth", "solvency_inr"):
        value, quote = grounded_amount(found.get("net_worth_inr" if key == "net_worth" else key), text)
        if value is None:
            continue
        issued = grounded_day(found.get("solvency_issued_on"), text) if key == "solvency_inr" else None
        out.append(_proposal("financial", key, num=value, raw=fmt_inr(value), quote=quote,
                             payload={"issued_on": issued.isoformat() if issued else None} if key == "solvency_inr" else None,
                             missing=["issued_on"] if key == "solvency_inr" and not issued else []))

    works = found.get("projects") if isinstance(found.get("projects"), list) else []
    if not works and found.get("project_value_inr"):
        works = [{"value_inr": found["project_value_inr"]}]
    for w in works[:20]:
        if not isinstance(w, dict):
            continue
        name, client = _named(w.get("name"), text), _named(w.get("client"), text)
        value, quote = grounded_amount(w.get("value_inr"), text)
        if not name and value is None:
            continue
        done = grounded_day(w.get("completion_date"), text)
        year = done.year if done else _grounded_year(w.get("completion_year"), text)
        payload = {"name": name, "client": client, "value_inr": value, "completion_year": year,
                   "completion_date": done.isoformat() if done else None}
        out.append(_proposal("project", name or "", num=value, payload=payload, quote=quote,
                             missing=[k for k, v in (("name", name), ("client", client), ("value_inr", value), ("completion_date", year)) if not v]))

    if category == "certifications_licenses" or (found.get("certificate_name") and category in ("other", "old_bid")):
        name = _named(found.get("certificate_name"), text)
        until = grounded_day(found.get("valid_until"), text)
        perpetual = bool(name) and all(c.kind in credentials.PERPETUAL for c in credentials.flat(name)) and bool(credentials.flat(name))
        out.append(_proposal("certification", name or "", raw=name, valid_until=until, payload={"name": name, "issuer": _named(found.get("issuer"), text)},
                             missing=[k for k, v in (("name", name), ("valid_until", until or perpetual)) if not v]))
    return out


# ── The same work, named twice ───────────────────────────────────────

_CLIENT_NOISE = {"of", "the", "and", "for", "to", "in", "at", "shri", "m", "s", "ms", "ltd", "limited", "pvt", "private", "executive", "superintending",
                 "engineer", "office", "officer", "division", "department", "dept", "circle", "govt", "government"}


def _tokens(text: Any) -> list[str]:
    return [w for w in re.split(r"[\s,;:()/&\-–|'\"]+", str(text or "").lower().replace(".", "")) if w]


def _same_client(a: Any, b: Any) -> bool:
    """Unless both are known and share nothing. "PWD Pen" and "Public Works Division, Pen" share a word; "PWD" is found in the initials."""
    x, y = _tokens(a), _tokens(b)
    known = set(x) - _CLIENT_NOISE, set(y) - _CLIENT_NOISE
    if not known[0] or not known[1] or known[0] & known[1]:
        return True
    return any(len(w) > 1 and w in "".join(v[0] for v in other) for mine, other in ((x, y), (y, x)) for w in mine)


def _same_word(a: str, b: str) -> bool:
    """Wadgaon and Vadgaon, "const" and "construction"; never two different numbers."""
    if any(c.isdigit() for c in a + b) or min(len(a), len(b)) < 4:
        return a == b
    return a.startswith(b) or b.startswith(a) or SequenceMatcher(None, a, b).ratio() >= 0.8


def _iso(v: Any) -> date | None:
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def same_work(a: dict, b: dict) -> bool:
    """
    One work read from two papers, or typed and then read from its certificate. Counted twice it could meet a condition that asks
    for two works. The yearly repeat of a work, another client and another chainage are different works.
    """
    p, q = a.get("payload") or {}, b.get("payload") or {}
    names = [{*_tokens(x.get("name") or t.get("key"))} - {"of", "the", "and", "for", "to", "in", "at"} for x, t in ((p, a), (q, b))]
    few, many = sorted(names, key=len)
    # Works in two villages share every word but one, so each word of the shorter name must be in the longer one.
    if not few or (few != many and (len(few) < 3 or not all(any(_same_word(w, x) for x in many) for w in few - many))):
        return False
    figures = [{w for w in n if any(c.isdigit() for c in w)} for n in (few, many)]
    if all(figures) and not (figures[0] <= figures[1] or figures[1] <= figures[0]):
        return False
    va, vb = (float(t["num"]) if t.get("num") else None for t in (a, b))
    if va and vb and not 0.75 <= va / vb <= 1 / 0.75:
        return False
    done, year = [_iso(x.get("completion_date")) for x in (p, q)], [str(x.get("completion_year") or "") for x in (p, q)]
    if all(done):
        if abs((done[0] - done[1]).days) > 180:
            return False
    elif all(year) and year[0] != year[1]:
        return False
    return _same_client(p.get("client"), q.get("client"))


def saved_of(facts: list[CompanyFact]) -> list[CompanyFact]:
    return [f for f in facts if f.fact_category != PENDING and not is_unconfirmed(f)]


def _saved_twin(t: dict, saved: list[CompanyFact]) -> CompanyFact | None:
    """The saved detail that confirming this one would replace."""
    if t.get("category") == "project":
        return next((f for f in saved if f.fact_category == "project" and same_work(target_of(f), t)), None)
    key = (t.get("key") or "").lower()
    return next((f for f in saved if f.fact_key.lower() == key), None) if key else None


def replaces(f: CompanyFact, saved: list[CompanyFact]) -> str | None:
    """What a yes would replace now. What is stored with the proposal was true when the paper was read."""
    t = target_of(f)
    twin = _saved_twin(t, [s for s in saved if s.id != f.id])
    return _shown(twin) if twin is not None and not _same_value(twin, t) else None


# The document itself proves these numbers, and they are read by pattern, not by a model.
_IDENTITY_DOC = {"gst_cert": "gstin", "pan_card": "pan"}


async def save_proposals(db: AsyncSession, tenant_id: uuid.UUID, items: list[dict[str, Any]], *, doc: CompanyDocument | None,
                         filename: str, source_type: str, ask_all: bool = False) -> list[CompanyFact]:
    """Queue what was read for the user to confirm. Something already saved with the same value is not asked again."""
    await lock_tenant(db, tenant_id)  # papers read at the same time must see each other's proposals
    existing = (await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == tenant_id))).scalars().all()
    saved = saved_of(existing)
    waiting = {_identity(f.json_payload.get("target") or {}) for f in existing if f.fact_category == PENDING and isinstance(f.json_payload, dict)}
    out = []
    for p in items:
        t = p["target"]
        now = _saved_twin(t, saved)
        if _identity(t) in waiting or (now is not None and _same_value(now, t)):
            continue
        if not ask_all and doc is not None and _IDENTITY_DOC.get(doc.doc_type) == t["key"] and now is None and (
                t["key"] != "gstin" or valid_gstin(t["raw"])):  # a misread digit is the user's to correct
            f = CompanyFact(id=uuid.uuid4(), tenant_id=tenant_id, fact_category="registration", fact_key=t["key"], raw_value=t["raw"],
                            source_type="document_number", source_doc_id=doc.id, verification_status="verified", confidence=1.0)
        else:
            fid = uuid.uuid4()
            f = CompanyFact(id=fid, tenant_id=tenant_id, fact_category=PENDING, fact_key=f"pending:{fid}", raw_value=t["raw"],
                            json_payload={**p, "filename": filename, "replaces": _shown(now) if now is not None else None},
                            source_type=source_type, source_doc_id=doc.id if doc else None, verification_status="needs_confirmation")
        db.add(f)
        out.append(f)
        waiting.add(_identity(t))
    await db.flush()
    return out


def _identity(t: dict) -> tuple:
    p = (t.get("payload") or {}) if t.get("category") == "project" else {}
    return p.get("client"), p.get("completion_date"), p.get("completion_year"), t.get("category"), (t.get("key") or "").lower(), t.get("raw"), float(t["num"]) if t.get("num") else None, t.get("valid_until")


def among(items: list[dict[str, Any]], targets: list[dict]) -> list[dict[str, Any]]:
    wanted = {_identity(t) for t in targets}
    return [p for p in items if _identity(p["target"]) in wanted]


def _same_value(f: CompanyFact, t: dict) -> bool:
    p, q = t.get("payload") or {}, f.json_payload if isinstance(f.json_payload, dict) else {}
    if t.get("category") == "project" and p.get("completion_date") and p["completion_date"] != q.get("completion_date"):
        return False  # the paper knows the date
    if t.get("num"):
        return f.numeric_value is not None and abs(float(f.numeric_value) - float(t["num"])) < 1
    if t.get("valid_until"):
        return bool(f.valid_until) and f.valid_until.date().isoformat() == t["valid_until"]
    return (f.raw_value or "").strip().upper() == (t.get("raw") or "").strip().upper()


def _shown(f: CompanyFact) -> str | None:
    if f.fact_category == "project":
        return f"{(f.json_payload or {}).get('name') or f.fact_key}, {fmt_inr(float(f.numeric_value or 0))}"
    return fmt_inr(float(f.numeric_value)) if f.numeric_value else f.raw_value


# ── Confirming ───────────────────────────────────────────────────────

_TYPE = {"project": "work", "certification": "certificate"}
_LABEL = {"gstin": "GSTIN", "pan": "PAN", "udyam": "Udyam registration", "signatory_name": "Authorised signatory", "location": "Registered address",
          "business_type": "Business type", "net_worth": "Net worth",
          "solvency_inr": "Solvency certificate", "max_turnover_a": "Best yearly turnover"}
_REQUIRED = {"turnover": ("year", "value_inr"), "work": ("name", "client", "value_inr"), "certificate": ("name",), "amount": ("value_inr",),
             "registration": ("number",)}


_GUESSED = ("Public Authority", "Government / PSU Client", "Public Sector Client", "Accredited Body", "Accredited Registrar", "Executed Work")


def target_of(f: CompanyFact) -> dict[str, Any]:
    if f.fact_category == PENDING:
        return dict((f.json_payload or {}).get("target") or {})
    payload = dict(f.json_payload) if isinstance(f.json_payload, dict) else {}
    if f.source_type == "document_ai_extracted":
        # Older versions filled an unread year, client or issuer with these. Ask for them again.
        payload.pop("completion_year", None)
        payload = {k: v for k, v in payload.items() if v not in _GUESSED}
    return {"category": f.fact_category, "key": f.fact_key, "raw": f.raw_value, "num": float(f.numeric_value) if f.numeric_value else None,
            "payload": payload, "valid_until": f.valid_until.date().isoformat() if f.valid_until else None}


def _kind(t: dict) -> str:
    if (t.get("category") or "") in _TYPE:
        return _TYPE[t["category"]]
    if (t.get("key") or "").startswith("turnover"):
        return "turnover"
    return "amount" if t.get("category") == "financial" else "registration"


def _fields(t: dict) -> dict[str, Any]:
    p, kind = t.get("payload") or {}, _kind(t)
    if kind == "turnover":
        return {"year": p.get("year"), "value_inr": t.get("num")}
    if kind == "work":
        return {k: p.get(k) for k in ("name", "client", "completion_date", "completion_year", "category", "completion_status", "role",
                                      "share_pct")} | {"value_inr": t.get("num"), "name": p.get("name") or t.get("key") or None}
    if kind == "certificate":
        return {"name": p.get("name") or t.get("key") or None, "issuer": p.get("issuer"), "valid_until": t.get("valid_until")}
    if kind == "amount":
        return {"value_inr": t.get("num"), **({"issued_on": p.get("issued_on")} if t.get("key") == "solvency_inr" else {})}
    return {"number": t.get("raw"), **({"msme_category": p.get("msme_category"), "activity": p.get("activity")} if t.get("key") == "udyam" else {})}


def view(f: CompanyFact, saved: list[CompanyFact]) -> dict[str, Any]:
    t, p = target_of(f), f.json_payload if isinstance(f.json_payload, dict) else {}
    kind, fields = _kind(t), _fields(t)
    label = {"turnover": f"Turnover {fy_label(fields['year'])}" if fields.get("year") else "Turnover, year not found", "work": "Completed work",
             "certificate": "Certificate"}.get(kind) or _LABEL.get(t.get("key") or "", "Company detail")
    if f.fact_category == PENDING:
        missing = p.get("missing") or []
    else:       # a row saved by an older version, when missing years and dates were filled in with a guess
        missing = [k for k in _REQUIRED[kind] if not fields.get(k)] + (["completion_date"] if kind == "work" else []) + (
            ["valid_until"] if kind == "certificate" and not fields.get("valid_until") else [])
    return {"id": str(f.id), "type": kind, "key": t.get("key"), "label": label, "fields": fields, "missing": missing,
            "required": list(_REQUIRED[kind]), "quote": p.get("quote"), "replaces": replaces(f, saved), "filename": p.get("filename"),
            "document_id": str(f.source_doc_id) if f.source_doc_id else None}


def waiting(facts: list[CompanyFact]) -> list[CompanyFact]:
    return [f for f in facts if f.verification_status in READ_STATUSES]


class NotReady(ValueError):
    """A detail the user has to fill in first."""


def _number(v: Any, what: str) -> float:
    try:
        n = float(v)
    except (TypeError, ValueError):
        n = 0
    if not 0 < n <= 1e13:
        raise NotReady(f"Enter {what} in rupees.")
    return n


def _year(v: Any) -> int:
    try:
        return int(v)
    except (TypeError, ValueError, OverflowError) as exc:
        raise NotReady("Choose a year.") from exc


def _day(v: Any, what: str) -> date | None:
    if v in (None, ""):
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError as exc:
        raise NotReady(f"Enter {what} as a date.") from exc


def _apply_edits(t: dict, edits: dict[str, Any]) -> dict[str, Any]:
    """The confirmed fact's columns, from the proposal with the user's edits on top."""
    kind, f = _kind(t), {**_fields(t), **edits}
    empty = [k for k in _REQUIRED[kind] if f.get(k) in (None, "")]
    if empty:
        names = {"year": "the financial year", "value_inr": "the amount", "name": "the name", "client": "the client", "number": "the number"}
        raise NotReady("Fill in " + " and ".join(names[k] for k in empty) + ".")
    if kind == "turnover":
        year, value = _year(f["year"]), _number(f["value_inr"], "the turnover")
        if not 1980 <= year <= date.today().year + 1:
            raise NotReady("Choose a financial year.")
        return {"category": "financial", "key": f"turnover_fy{year}", "raw": f"Turnover {fy_label(year)}: {fmt_inr(value)}", "num": value,
                "payload": {"year": year, "value_inr": value}, "valid_until": None}
    if kind == "work":
        value, done = _number(f["value_inr"], "the value"), _day(f.get("completion_date"), "the completion date")
        # The year read from the paper stands only while no exact date is given.
        year = done.year if done else f.get("completion_year")
        payload = {k: f.get(k) for k in ("name", "client", "category", "completion_status", "role", "share_pct") if f.get(k) not in (None, "")}
        payload |= {"value_inr": value, "completion_year": _year(year) if year else None, "completion_date": done.isoformat() if done else None}
        return {"category": "project", "key": str(f["name"])[:128], "raw": f"{f['name']} for {f['client']} ({fmt_inr(value)})", "num": value,
                "payload": payload, "valid_until": None}
    if kind == "certificate":
        until = _day(f.get("valid_until"), "the expiry")
        return {"category": "certification", "key": str(f["name"])[:128], "raw": str(f["name"]), "num": None,
                "payload": {"name": f["name"], "issuer": f.get("issuer") or None}, "valid_until": until}
    if kind == "amount":
        value, issued = _number(f["value_inr"], "the amount"), _day(f.get("issued_on"), "the date of issue")
        return {"category": "financial", "key": t["key"], "raw": fmt_inr(value), "num": value,
                "payload": {"issued_on": issued.isoformat()} if issued else None, "valid_until": None}
    number = str(f["number"]).strip()
    rx = {"gstin": GSTIN_RE, "pan": PAN_RE, "udyam": UDYAM_RE}.get(t["key"])
    if rx:
        number = number.upper()
        if not rx.fullmatch(number):
            raise NotReady("Check the number: it does not look right.")
        if t["key"] == "gstin" and not valid_gstin(number):
            raise NotReady("One character of this GSTIN is wrong. Compare it with your GST certificate.")
    payload = {"msme_category": f.get("msme_category") or None, "activity": f.get("activity") or None} if t["key"] == "udyam" else None
    return {"category": "registration", "key": t["key"], "raw": number, "num": None, "payload": payload, "valid_until": None}


async def confirm(db: AsyncSession, fact: CompanyFact, edits: dict[str, Any] | None = None) -> CompanyFact:
    """Turn a proposal into a company fact. A single-valued detail replaces the saved one, a work only the same work."""
    new = _apply_edits(target_of(fact), edits or {})
    row = None
    if new["category"] != "project":
        same = (await db.execute(select(CompanyFact).where(
            CompanyFact.tenant_id == fact.tenant_id, CompanyFact.fact_key == new["key"], CompanyFact.id != fact.id)
            .order_by(CompanyFact.created_at))).scalars().all()
        row = same[0] if same else None
        for extra in same[1:]:
            await db.delete(extra)
    else:
        rows = (await db.execute(select(CompanyFact).where(CompanyFact.tenant_id == fact.tenant_id, CompanyFact.fact_category == "project",
                                                           CompanyFact.id != fact.id).order_by(CompanyFact.created_at))).scalars().all()
        row = _saved_twin(new, saved_of(rows))
        if row is not None:  # what the user said about the work and the paper does not mention stays
            old = row.json_payload if isinstance(row.json_payload, dict) else {}
            keep = ["category", "completion_status", "role", "share_pct"] + ([] if new["payload"].get("completion_year") else ["completion_date", "completion_year"])
            new["payload"] |= {k: old[k] for k in keep if old.get(k) and not new["payload"].get(k)}
    if row is not None:
        await db.delete(fact)
    else:
        row = fact
    row.fact_category, row.fact_key, row.raw_value, row.numeric_value = new["category"], new["key"], new["raw"], new["num"]
    row.json_payload = new["payload"]
    row.valid_until = datetime.combine(new["valid_until"], datetime.min.time()) if new["valid_until"] else None
    row.source_type, row.source_doc_id = "document_confirmed", fact.source_doc_id
    row.verification_status, row.confidence = "verified", 1.0
    await db.flush()
    return row


def sure_ones(facts: list[CompanyFact]) -> list[CompanyFact]:
    """Of all the facts of a company, the proposals one yes can cover: complete, replacing nothing saved, and not in two papers
    with different values. Of the same work in two papers only the first."""
    saved = saved_of(facts)
    ready = [f for f in facts if f.fact_category == PENDING and not (v := view(f, saved))["missing"] and not v["replaces"]]
    values: dict[str, set] = {}
    for f in ready:
        t = target_of(f)
        if t["category"] != "project":
            values.setdefault(t["key"].lower(), set()).add((t["raw"], t["num"]))
    ready = [f for f in ready if (t := target_of(f))["key"] != "gstin" or valid_gstin(t["raw"])]
    works: list[dict] = []
    out = []
    for f in ready:
        t = target_of(f)
        if t["category"] != "project":
            out += [f] if len(values[t["key"].lower()]) == 1 else []
        elif not any(same_work(t, w) for w in works):
            works.append(t)
            out.append(f)
    return out
