"""Tender alerts we can offer a company from what it already gave us: its works, state, turnover and past tenders. Free: no AI, no feed call."""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta
from typing import Any, NamedTuple

from sqlalchemy import select

from app.models import CompanyFact, Tender
from app.services.credentials import GST_STATE, STATES
from app.services.work_nature import nature_of

# What to search for each kind of work, and how we call it. Kinds that say little (civil) are not offered.
KINDS: dict[str, tuple[str, str]] = {
    "road": ("Roads", "road, cement concrete, bituminous, paver block"),
    "bridge": ("Bridges and culverts", "bridge, culvert, flyover"),
    "building": ("Buildings", "building, hostel, quarters, school"),
    "water_supply": ("Water supply", "water supply, pipeline, overhead tank, borewell"),
    "sewerage": ("Drains and sewers", "sewer, drain, sewage treatment"),
    "irrigation": ("Irrigation", "canal, irrigation, dam, embankment"),
    "electrical": ("Electrical works", "electrification, substation, transformer, street light"),
    "steel": ("Steel structures", "structural steel, steel shed, girder"),
    "solar": ("Solar", "solar, photovoltaic"),
    "railway": ("Railway track", "railway track, permanent way, siding"),
    "hvac_mechanical": ("Lifts, AC and fire fighting", "lift, air conditioning, fire fighting"),
    "it": ("IT and CCTV", "software, CCTV, networking, computer"),
    "facility_services": ("Housekeeping and manpower", "housekeeping, manpower, security guard, sanitation"),
    "horticulture": ("Gardens and plantation", "horticulture, plantation, landscaping"),
}
TURNOVER_NORM = 0.30  # most works ask for a yearly turnover of 30% of the value, so 1/0.30 of it is the most to look at


class Traits(NamedTuple):
    state: str | None        # as the feed writes it: "uttar-pradesh"
    kinds: list[str]         # work they do, the most frequent first
    done: set[str]           # kinds among their completed works
    turnover: float


def _state_of(facts: list[CompanyFact]) -> str | None:
    by_place = [s for f in facts if f.fact_key in ("location", "region_of_operations") for s in STATES if s in (f.raw_value or "").lower()]
    by_gst = [GST_STATE.get((f.raw_value or "").strip()[:2]) for f in facts if "gst" in (f.fact_key or "").lower()]
    found = next((s for s in (*by_place, *by_gst) if s), None)
    return found.replace(" ", "-") if found else None


async def traits(db, tenant_ids) -> dict[Any, Traits]:
    ids = list(tenant_ids)
    facts: dict[Any, list[CompanyFact]] = defaultdict(list)
    for f in (await db.execute(select(CompanyFact).where(CompanyFact.tenant_id.in_(ids)))).scalars():
        facts[f.tenant_id].append(f)
    titles: dict[Any, list[str]] = defaultdict(list)
    for t, title in (await db.execute(select(Tender.tenant_id, Tender.title).where(
            Tender.tenant_id.in_(ids), Tender.created_at >= datetime.utcnow() - timedelta(days=365))
            .order_by(Tender.created_at.desc()))).all():
        titles[t].append(title)
    out = {}
    for t in ids:
        works = [f.fact_key for f in facts[t] if (f.fact_category or "").lower() in ("project", "projects", "experience")]
        done = Counter(k for w in works for k in nature_of(w).kinds if k in KINDS)
        opened = Counter(k for w in titles[t][:30] for k in nature_of(w).kinds if k in KINDS)
        turnover = max((float(f.numeric_value) for f in facts[t] if "turnover" in (f.fact_key or "").lower() and f.numeric_value), default=0.0)
        out[t] = Traits(_state_of(facts[t]), [k for k, _ in (done + done + opened).most_common()], set(done), turnover)  # work done counts double
    return out


async def ideas(db, tenant_id) -> list[dict[str, Any]]:
    """Up to three alerts: [{name, filters, because}]. Empty when we know nothing about their work yet."""
    t = (await traits(db, [tenant_id]))[tenant_id]
    out = []
    for k in t.kinds[:3]:
        name, words = KINDS[k]
        filters = {"words": words}
        because = ["your completed works" if k in t.done else "tenders you opened"]
        if t.state:
            filters["state"] = t.state
            because.append("your state")
        if (most := int(round(t.turnover / TURNOVER_NORM, -5))) > 0:
            filters["value"] = f"-{most}"
            because.append("your turnover")
        out.append({"name": name + (f" in {t.state.replace('-', ' ').title()}" if t.state else ""), "filters": filters, "because": because})
    return out
