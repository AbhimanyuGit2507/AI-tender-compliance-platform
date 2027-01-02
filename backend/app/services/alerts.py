"""
BidBharo — Tender alerts: Find-page filters -> ITR feed params, and the digest job (which also stores each
alert's `new_count`: listing alerts never calls the billed feed).

Filters are strings. The Find page's URL keys: q, state, category, closing (days), value ("min-max", either side
optional), fit ("1" = likely to qualify only), sort. An alert can also have:
  words        any of these, comma separated: "road, cement concrete, culvert"
  not_words    none of these in the title or the buyer's name
  more_states  up to 2 more states, comma separated (each is one more paid search)
  not_states   never from these states (from "Not for me")
  dept         department family of the feed (pwd, railway, ...)
  emd_max      EMD at most this many rupees
  emd_free     "1" = no EMD, or an exemption
"""
from __future__ import annotations

import json
import math
import re
import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Any

import structlog
from sqlalchemy import func, select

from app.core.deadlines import closes, closing_text, now_india, parse_closing
from app.models import EmailSuppression, SavedSearch, Tenant, User, WhatsAppLog
from app.services import credits as credits_svc
from app.services.email.tokens import make_token
from app.services.memberships import role_in, works_in
from app.services.messages import links
from app.services.messages.control import get_control, is_on
from app.services.messages.once import NOT_SENT, locks, was_mailed, was_whatsapped
from app.services.messages.prefs import wants_email, wants_whatsapp
from app.services.scheduler import IST, ist_date, today_ist
from app.services.tender_feed import ITRClient, TenderFeedError, get_tender_feed

logger = structlog.get_logger(__name__)

FIND_KEYS = ("q", "state", "category", "closing", "value", "fit", "sort")
LIST_KEYS = {"words": 10, "not_words": 15, "more_states": 2, "not_states": 10}  # how many each may hold
FILTER_KEYS = (*FIND_KEYS, *LIST_KEYS, "dept", "emd_max", "emd_free")
FREQUENCIES = ("twice", "daily", "weekly")
SEEN_CAP = 500
DIGEST_MAX_PER_SEARCH = 10
MORE_IS_TOO_MANY = 20           # beyond the ten we send, this many more means the alert is too wide
LOW_SEARCHES = 3                # left in a pack: the alert email says so
AWAY_DAYS = 45                  # not seen for this long: daily alerts come on Mondays only
FREE_DAILY_DAYS = 14            # a company that never bought: its alert runs each morning this long, then once a week
WHATSAPP_A_WEEK = 2             # new tenders pushed on WhatsApp with a pack (Rs 1.02 each); a pass has one a day, free none
RECENT = timedelta(days=7)      # what the answer to NEW on WhatsApp goes back to
_MEANING = "related by meaning"  # the feed fills short result lists with these; they are not matches
_RANK = {"QUALIFIED": 0, "NEEDS_REVIEW": 1, "NEEDS_PROFILE": 1, "DISQUALIFIED": 2}


def _num(v: str) -> float | None:
    v = (v or "").strip()
    if not v:
        return None
    if not math.isfinite(n := float(v)):  # "nan" and "inf" are numbers to Python
        raise ValueError("not a number")
    return n


def items_of(value: str | None) -> list[str]:
    return [w for w in (p.strip() for p in str(value or "").split(",")) if w]


def _word(w: str) -> str:
    """One word or phrase for the feed's search box, without its own operators."""
    return re.sub(r"\s+", " ", re.sub(r'["\-()|&!:*<>]', " ", w)).strip()


def search_text(f: dict[str, str]) -> str:
    """`road -supply or culvert -supply`: any of the words, none of the others (the feed reads web search syntax)."""
    wanted = [w for w in map(_word, items_of(f.get("words"))) if w]
    if f.get("q"):
        wanted = [f["q"], *wanted] if not wanted or f["q"] not in wanted else wanted
    without = "".join(f' -"{w}"' if " " in w else f" -{w}" for w in map(_word, items_of(f.get("not_words"))) if w)
    return " or ".join(w + without for w in wanted) if wanted else without.strip()


def feed_params(filters: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """(ITR search params, qualified_only). Mirrors src/services/api.js getDiscoveryFeed."""
    f = {k: str(v).strip() for k, v in (filters or {}).items() if k in FILTER_KEYS and v not in (None, "")}
    params: dict[str, Any] = {"q": search_text(f) or None}
    for k in ("state", "category", "dept"):
        if f.get(k) and f[k] != "all":
            params[k] = f[k]
    if f.get("closing"):
        params["closing_within_days"] = int(f["closing"])
    if f.get("value"):
        lo, _, hi = f["value"].partition("-")
        params["min_value"], params["max_value"] = _num(lo), _num(hi)
    if f.get("emd_max"):
        params["max_emd"] = _num(f["emd_max"])
    if f.get("emd_free") == "1":
        params["emd_exempt"] = True
    if f.get("sort"):
        params["sort"] = f["sort"]
    return {k: v for k, v in params.items() if v is not None}, f.get("fit") == "1"


def validate_filters(filters: dict[str, Any]) -> dict[str, str]:
    """Keep known keys as strings; raise ValueError on a malformed value."""
    clean = {k: str(v).strip()[:600 if k in LIST_KEYS else 200] for k, v in (filters or {}).items()
             if k in FILTER_KEYS and v is not None and str(v).strip() != ""}
    if "closing" in clean and not (clean["closing"].isdigit() and 1 <= int(clean["closing"]) <= 365):
        raise ValueError("closing must be a number of days between 1 and 365")
    if "value" in clean:
        lo, sep, hi = clean["value"].partition("-")
        try:
            vals = [_num(lo), _num(hi)]
        except ValueError:
            raise ValueError("value must look like 'min-max' in rupees") from None
        if not sep or any(v is not None and v < 0 for v in vals):
            raise ValueError("value must look like 'min-max' in rupees")
        if None not in vals and vals[0] > vals[1]:
            raise ValueError("The lowest value is above the highest")
    if "emd_max" in clean and not re.fullmatch(r"[0-9]{1,15}", clean["emd_max"]):
        raise ValueError("The highest EMD must be a number of rupees")
    for k, most in LIST_KEYS.items():
        if k in clean:
            parts = list(dict.fromkeys(w[:60] for w in items_of(clean[k])))
            if len(parts) > most:
                raise ValueError(f"At most {most} {'states' if 'states' in k else 'words'} here")
            clean[k] = ", ".join(parts)
    if clean.get("more_states") and not clean.get("state"):
        raise ValueError("Choose the first state")
    if "sort" in clean and clean["sort"] not in ("relevance", "closing", "newest", "value", "value_asc"):
        raise ValueError("unknown sort")
    return clean


def _published_within(search: SavedSearch) -> int:
    """How far back to look: a new alert starts with the last week, after that only what came since the last run."""
    if search.last_run_at is None:
        return 7
    return min(14, max(2, (datetime.utcnow() - search.last_run_at).days + 2))


async def _search_newest(feed: ITRClient, search: SavedSearch, **billing) -> tuple[list[dict[str, Any]], bool]:
    params, qualified_only = feed_params(search.filters)
    params.update(sort="newest", status="active", per_page=50, published_within_days=_published_within(search))
    if not params.get("category"):
        params.pop("category", None)
    found: dict[str, dict[str, Any]] = {}
    for state in [params.get("state"), *items_of((search.filters or {}).get("more_states"))]:
        data = await feed.search(**{**params, **({"state": state} if state else {})}, **billing)
        for t in data.get("tenders", []):
            if t.get("irn") and _MEANING not in str(t.get("snippet") or "").lower():
                found.setdefault(t["irn"], t)
    return list(found.values()), qualified_only


# ── Digest job ──────────────────────────────────────────────────────

def _fmt_inr(v: float | None) -> str:
    if not v:
        return "not published"
    if v >= 1_00_00_000:
        return f"₹{v / 1_00_00_000:.2f} Cr"
    if v >= 1_00_000:
        return f"₹{v / 1_00_000:.2f} L"
    return f"₹{v:,.0f}"


def _fmt_closing(value: str | None) -> str:
    return closing_text(parse_closing(value)) or "not published"


def _left_out(t: dict[str, Any], filters: dict[str, Any]) -> bool:
    """The feed looks in the documents too; the words to leave out are checked here in the title and buyer."""
    text = f"{t.get('title') or ''} {t.get('buyer') if isinstance(t.get('buyer'), str) else ''}".lower()
    if any(re.search(rf"(?<!\w){re.escape(w.lower())}", text) for w in map(_word, items_of(filters.get("not_words"))) if w):
        return True
    return (t.get("state") or "") in items_of(filters.get("not_states"))


def why_matched(t: dict[str, Any], filters: dict[str, Any]) -> str:
    """In plain words, what in the alert this tender met."""
    title = (t.get("title") or "").lower()
    wanted = [w for w in [*items_of(filters.get("words")), filters.get("q") or ""] if w]
    said = [w for w in wanted if _word(w) and _word(w).lower() in title]
    parts = [f"“{w}” is in the title" for w in said[:2]] or ([f"“{wanted[0]}” is in its text"] if len(wanted) == 1 else [])
    if filters.get("state") and t.get("state"):
        parts.append(t["state"].replace("-", " ").title())
    if filters.get("value") and t.get("value_inr"):
        parts.append("in your value range")
    if (filters.get("emd_free") == "1") or (filters.get("emd_max") and t.get("emd_inr")):
        parts.append("EMD within your limit")
    return ", ".join(parts)


def _feedback_link(search: SavedSearch, t: dict[str, Any]) -> str:
    about = json.dumps([str(search.id), t["irn"], t.get("value_inr"), t.get("state"), (t.get("title") or "")[:120]],
                       ensure_ascii=False, separators=(",", ":"))
    return links.url("/api/alerts/feedback?token=" + make_token(about, links.FEEDBACK, ttl_days=60))


async def select_new_matches(feed: ITRClient, search: SavedSearch, profile, **billing) -> tuple[list[dict[str, Any]], int]:
    """
    (what to send, how many more matched). Still open, not sent before; the ones they may qualify for come first, newest
    first among equals, at most 10. Raises TenderFeedError.
    """
    from app.api.discovery import _prequalify
    tenders, qualified_only = await _search_newest(feed, search, **billing)
    filters = search.filters or {}
    seen = set(search.seen_irns or [])
    now = now_india()
    picked: list[dict[str, Any]] = []
    for t in tenders:
        closing = parse_closing(t.get("closing_at"))
        if t["irn"] in seen or (closing is not None and closes(closing) <= now) or _left_out(t, filters):
            continue
        qual = _prequalify(profile, t.get("value_inr"), t.get("emd_inr"), t.get("category"))
        # Without turnover and works nobody can be judged: send the tender and say so, rather than stay silent for ever.
        if qualified_only and qual.verdict not in ("QUALIFIED", "NEEDS_PROFILE"):
            continue
        picked.append({
            "irn": t["irn"],
            "title": t.get("title") or "Untitled tender",
            "authority": t.get("buyer") if isinstance(t.get("buyer"), str) else None,
            "state": (t.get("state") or "").replace("-", " ").title() or None,
            "value": _fmt_inr(t.get("value_inr")),
            "emd": _fmt_inr(t.get("emd_inr")) if t.get("emd_inr") else None,
            "closing": _fmt_closing(t.get("closing_at")),
            "closing_at": t.get("closing_at") if isinstance(t.get("closing_at"), str) else None,
            "verdict": qual.verdict,
            "basis": qual.basis,
            "why": why_matched(t, filters),
            "link": links.url(f"/find/{t['irn']}"),
            "not_for_me": _feedback_link(search, t),
        })
    picked.sort(key=lambda i: _RANK.get(i["verdict"], 1))
    return picked[:DIGEST_MAX_PER_SEARCH], max(0, len(picked) - DIGEST_MAX_PER_SEARCH)


def _due(search: SavedSearch, user: User, slot: str, monday: bool, plan: credits_svc.AlertPlan | None = None) -> bool:
    """`plan` None: a company that never bought, or whose searches are used up or a year old."""
    now = datetime.utcnow()
    away = user.last_seen_at is not None and now - user.last_seen_at > timedelta(days=AWAY_DAYS)
    if slot == "afternoon":
        return search.frequency == "twice" and not away and plan is not None and plan.kind == "pass"
    if search.frequency == "weekly" or away:
        return monday
    if plan is not None:
        return True
    # Free ones after their first two weeks: a week apart, on any day, so that the few free searches a day go round.
    new = search.created_at is None or now - search.created_at < timedelta(days=FREE_DAILY_DAYS)
    return new or search.last_run_at is None or now - search.last_run_at > timedelta(days=6, hours=12)


def calls(s: SavedSearch) -> int:
    """Billed searches of one run: one for each state."""
    return 1 + len(items_of((s.filters or {}).get("more_states")))


def alerts_query(*where):
    """(alert, its person) of every alert that can run, the oldest first."""
    return (select(SavedSearch, User)
            .join(User, User.id == SavedSearch.user_id).join(Tenant, Tenant.id == SavedSearch.tenant_id)
            # Someone who left the company must not hold the place of its first alert.
            .where(User.email.is_not(None), User.is_anonymous.is_(False), Tenant.is_active.is_(True), works_in(SavedSearch.tenant_id), *where)
            .order_by(SavedSearch.created_at))


@dataclass(frozen=True)
class Ways:
    """How new tenders can go out now: the admin's switches, and the addresses that bounced or said stop."""
    email: bool
    whatsapp: bool
    dead: frozenset[str]

    def mail(self, s: SavedSearch, u: User) -> bool:
        return bool(self.email and s.email_digest and wants_email(u, "tender_alerts") and (u.email or "").strip().lower() not in self.dead)

    def chat(self, s: SavedSearch, u: User) -> bool:
        return bool(self.whatsapp and s.whatsapp and wants_whatsapp(u, "tender_alerts"))


async def _ways(db, rows) -> Ways:
    emails = {(u.email or "").strip().lower() for _, u in rows}
    dead = (await db.execute(select(EmailSuppression.email).where(EmailSuppression.email.in_(emails)))).scalars() if emails else ()
    return Ways(await is_on("tender_digest", "email"), await is_on("tender_digest", "whatsapp"), frozenset(dead))


def _wanted(search: SavedSearch, user: User, ways: Ways = Ways(True, True, frozenset())) -> bool:
    """
    An alert with no channel shows its matches in the app only. One with channels rests, and takes no search, while
    none of them can reach the person.
    """
    if not search.email_digest and not search.whatsapp:
        return True
    return ways.mail(search, user) or ways.chat(search, user)


def covered(rows, plans: dict[uuid.UUID, credits_svc.AlertPlan], ways: Ways = Ways(True, True, frozenset())) -> set[uuid.UUID]:
    """The alerts a pack or pass runs: with a pack all of them while it has searches left, with a pass the oldest that fit in a day."""
    left = {p.pool: p.searches for p in plans.values() if p.kind == "pass"}
    out = set()
    for s, u in rows:
        plan = plans.get(s.tenant_id)
        if plan is None or not _wanted(s, u, ways):
            continue
        need = calls(s) * (2 if s.frequency == "twice" else 1)
        if plan.kind == "pack":
            if plan.searches:
                out.add(s.id)
        elif need <= left[plan.pool]:
            left[plan.pool] -= need
            out.add(s.id)
    return out


async def state_for(db, tenant_id: uuid.UUID) -> dict[str, Any]:
    """What this company's alerts get and which of them run, for the alerts page."""
    plans = await credits_svc.alert_plans(db, tenant_id)
    plan = plans.get(tenant_id)
    rows = (await db.execute(alerts_query(SavedSearch.tenant_id.in_([tenant_id, *plans])))).all()
    ways = await _ways(db, rows)
    if plan is None or not plan.searches:
        mine = [s.id for s, u in rows if s.tenant_id == tenant_id and _wanted(s, u, ways)]
        running = mine[:1] if (await get_control(db)).free_alert_calls else []
        return {"kind": "free", "searches": 1, "used": plan.given if plan else 0, "until": None, "whatsapp_a_week": 0, "running": [str(i) for i in running]}
    ids = covered(rows, plans, ways)
    return {"kind": plan.kind, "searches": plan.searches, "given": plan.given,
            "until": plan.until and plan.until.isoformat(timespec="seconds") + "Z",
            "whatsapp_a_week": WHATSAPP_A_WEEK if plan.kind == "pack" else None,
            "running": [str(s.id) for s, _ in rows if s.tenant_id == tenant_id and s.id in ids]}


async def _whatsapp_room(db) -> Any:
    """(person, plan) -> may a message about new tenders go to them on WhatsApp now?"""
    now = datetime.utcnow()
    rows = (await db.execute(select(WhatsAppLog.user_id, func.count().filter(WhatsAppLog.created_at >= now - timedelta(hours=20)), func.count()).where(
        WhatsAppLog.template_name == "tender_digest_alert", WhatsAppLog.status.notin_(NOT_SENT),
        WhatsAppLog.created_at >= now - timedelta(days=6, hours=20)).group_by(WhatsAppLog.user_id))).all()
    told = {u: (int(day), int(week)) for u, day, week in rows}

    def room(user_id: uuid.UUID, plan: credits_svc.AlertPlan | None) -> bool:
        day, week = told.get(user_id, (0, 0))
        if plan is None or day:
            return False
        return plan.kind == "pass" or week < WHATSAPP_A_WEEK
    return room


async def run_daily_digest(payload: dict[str, Any] | None = None, ctx=None) -> dict[str, int]:
    """The morning and the afternoon run one after the other: when both are late, the second finds the alerts already run."""
    async with locks() as held:
        await held.wait("daily_digest")
        return await _run(payload)


async def _run(payload: dict[str, Any] | None) -> dict[str, int]:
    """
    One email (and WhatsApp message) per person with the new matches of all their alerts, then mark them seen.
    Each alert is a billed feed call for each of its states. A pack gives a number of searches; a pass runs 15 a day
    all year (credits.alert_plans). Who has none, or has used them, gets the first alert, from a small number of
    paid calls a day that the admin sets (messages.control: free_alert_calls); alerts with the same filters share
    one call, and who waited longest goes first.
    A job that starts again after a restart leaves out the alerts it already ran, and their calls stay counted.
    """
    from app.api.discovery import _load_vault_profile
    from app.services.email_service import get_email_service
    from app.services.jobs import _session

    feed = get_tender_feed()
    if feed is None or not (await is_on("tender_digest", "email") or await is_on("tender_digest", "whatsapp")):
        logger.info("digest_skipped", feed=feed is not None)
        return {"users": 0, "emails": 0}
    slot = (payload or {}).get("slot") or "morning"
    planned = bool(payload and payload.get("date"))
    day = date.fromisoformat(payload["date"]) if planned else today_ist()
    control = await get_control()
    # The afternoon's own runs begin at its hour; anything earlier today was the morning's.
    begins = datetime.combine(day, datetime.strptime(control.second_digest_hour if slot == "afternoon" else "00:00", "%H:%M").time(), IST)
    begins = begins.astimezone(timezone.utc).replace(tzinfo=None)

    def ran_already(s: SavedSearch) -> bool:
        return planned and s.last_run_at is not None and s.last_run_at >= begins and ist_date(s.last_run_at) == day

    async with _session() as db:
        rows = (await db.execute(alerts_query())).all()
        plans = {t: p for t, p in (await credits_svc.alert_plans(db)).items() if p.searches}
        room, ways = await _whatsapp_room(db), await _ways(db, rows)
    left_in = {p.pool: p.searches for p in plans.values() if p.kind == "pack"}
    in_plan, monday = covered(rows, plans, ways), day.weekday() == 0
    by_user: dict[tuple[uuid.UUID, uuid.UUID], list[SavedSearch]] = defaultdict(list)
    free: dict[uuid.UUID, tuple[tuple[uuid.UUID, uuid.UUID], SavedSearch]] = {}
    for s, u in rows:
        if not _wanted(s, u, ways):
            continue
        if plan := plans.get(s.tenant_id):
            if s.id not in in_plan or not _due(s, u, slot, monday, plan) or ran_already(s):
                continue
            # On WhatsApp only, and this week's messages are used: it runs, and is paid for, when there is room again.
            if s.whatsapp and not ways.mail(s, u) and not room(u.id, plan):
                continue
            if plan.kind == "pack":
                if left_in[plan.pool] <= 0:  # the oldest alerts go first; one with more states than are left still runs
                    continue
                left_in[plan.pool] -= calls(s)
            by_user[(s.user_id, s.tenant_id)].append(s)
        elif s.tenant_id not in free:
            free[s.tenant_id] = ((s.user_id, s.tenant_id), s)
            if not _due(s, u, slot, monday) or slot != "morning":
                free[s.tenant_id] = None  # its first alert is not due now; the next one does not take its place

    due_free = [x for x in free.values() if x]
    left = control.free_alert_calls - sum({json.dumps(s.filters, sort_keys=True): calls(s) for _, s in due_free if ran_already(s)}.values())
    shared: set[str] = set()
    for key, s in sorted((x for x in due_free if not ran_already(x[1])), key=lambda x: x[1].last_run_at or datetime.min):
        same = json.dumps([s.filters, _published_within(s)], sort_keys=True)
        cost = 0 if same in shared else calls(s)
        if cost <= left:
            left -= cost
            shared.add(same)
            by_user[key].append(s)

    emails = 0
    for (user_id, tenant_id), searches in by_user.items():
        try:
            emails += await _digest_for_user(feed, user_id, tenant_id, [s.id for s in searches], _load_vault_profile, get_email_service(),
                                             f"digest:{user_id}:{tenant_id}:{day.isoformat()}:{slot}" if planned else None,
                                             chat=room(user_id, plans.get(tenant_id)))
        except Exception as exc:  # one user's failure must not stop the others
            logger.error("digest_user_failed", user_id=str(user_id), error=str(exc)[:300])
    logger.info("digest_done", users=len(by_user), emails=emails)
    return {"users": len(by_user), "emails": emails}


def _nearly_used(left: int | None) -> str | None:
    """Under the matches in the email. The last search is told by a notification, which is also mailed (use_alert_searches)."""
    if not left or left > LOW_SEARCHES:
        return None
    return (f"Your pack has {left} tender search{'es' if left > 1 else ''} left. After that your first alert goes on free, about once a week. "
            "Any new pack or the annual pass gives more.")


def _short(i: dict[str, Any]) -> dict[str, Any]:
    return {k: i[k] for k in ("irn", "title", "value", "closing", "closing_at")}


async def recent_matches(db, user_id, tenant_ids) -> list[dict[str, Any]]:
    """What this person's alerts found in the last 7 days and is still open. Costs no search."""
    rows = (await db.execute(select(SavedSearch.last_matches).where(
        SavedSearch.user_id == user_id, SavedSearch.tenant_id.in_(tenant_ids),
        SavedSearch.last_match_at >= datetime.utcnow() - RECENT).order_by(SavedSearch.last_match_at.desc()))).scalars()
    now, out = now_india(), {}
    for t in (t for found in rows for t in found or []):
        closing = parse_closing(t.get("closing_at"))
        if closing is None or closes(closing) > now:
            out.setdefault(t["irn"], t)
    return list(out.values())


async def _digest_for_user(feed, user_id, tenant_id, search_ids, load_profile, email_svc, once: str | None = None,
                           chat: bool = True) -> int:
    """
    `once` names this person's digest of this run: found in the logs, it went out before a restart and is not sent again.
    `chat`: there is room for a WhatsApp message.
    """
    from app.services.jobs import _session
    async with _session() as db:
        user = await db.get(User, user_id)
        if await role_in(db, user_id, tenant_id) is None:  # left this company
            return 0
        searches = (await db.execute(select(SavedSearch).where(SavedSearch.id.in_(search_ids))
                                     .order_by(SavedSearch.created_at))).scalars().all()
        profile = await load_profile(db, tenant_id)
        ran: list[tuple[SavedSearch, list[dict[str, Any]], int]] = []
        for s in searches:
            try:
                items, more = await select_new_matches(feed, s, profile)
                ran.append((s, items, more))
            except (TenderFeedError, ValueError) as exc:
                logger.warning("digest_search_failed", search_id=str(s.id), error=str(exc)[:200])

        plan = (await credits_svc.alert_plans(db, tenant_id)).get(tenant_id)
        note = _nearly_used(max(0, plan.searches - sum(calls(s) for s, _, _ in ran))) if plan and plan.kind == "pack" else None

        def sections(chosen: list) -> list[dict[str, Any]]:
            told: set[str] = set()  # a tender two alerts match is listed once in a message
            out = []
            for s, items, more in chosen:
                fresh = [i for i in items if i["irn"] not in told]
                told.update(i["irn"] for i in fresh)
                if fresh:
                    out.append({"name": s.name, "items": fresh, "more": more if more >= MORE_IS_TOO_MANY else 0,
                                "edit_link": links.url(f"/find?alert={s.id}")})
            return out

        sent, failed, reached = 0, set(), set()  # alerts whose message did not go out, and those whose did
        ways = await _ways(db, [(None, user)])
        by_mail = [r for r in ran if ways.mail(r[0], user)]
        if mail := sections(by_mail):
            try:
                res = {"success": True} if once and await was_mailed(db, "tender_digest", once) else \
                    await email_svc.send_tender_digest(user.email, mail, tenant_id=tenant_id, related_id=once, note=note)
            except Exception as exc:
                res = {"success": False, "error": str(exc)}
            if res.get("success"):
                sent = 1
            else:
                logger.error("digest_email_failed", user_id=str(user_id), error=str(res.get("error"))[:300])
            (reached if sent else failed).update(s.id for s, _, _ in by_mail)
        # An alert whose email failed comes on both channels tomorrow.
        by_chat = [r for r in ran if chat and r[0].id not in failed and ways.chat(r[0], user)]
        if chat := sections(by_chat):
            about = once or f"digest:{user_id}:{today_ist().isoformat()}"
            try:
                from app.services.whatsapp_service import notify_user_whatsapp
                first = chat[0]["items"][0]
                res = None if once and await was_whatsapped(db, about, user_id) else await notify_user_whatsapp(
                    user, "tender_digest_alert",
                    [str(sum(len(x["items"]) for x in chat)), first["title"][:80], first["link"]], related_id=about)
            except Exception as exc:
                res = {"success": False, "error": str(exc)}
            if res and not res.get("success"):  # for example this month's limit
                logger.warning("digest_whatsapp_failed", user_id=str(user_id), error=str(res.get("error"))[:200])
                failed.update(s.id for s, _, _ in by_chat)
        now, told_of = datetime.utcnow(), 0
        for s, items, more in ran:
            s.new_count = len(items) + more
            s.last_match_at = now if items else s.last_match_at
            if items and s.id in failed - reached:
                continue  # seen_irns and last_run_at stay, so tomorrow's digest has these matches again; no search is taken
            told_of += calls(s)
            if items:
                s.last_matches = [_short(i) for i in items]
                s.seen_irns = ((s.seen_irns or []) + [i["irn"] for i in items])[-SEEN_CAP:]
            s.last_run_at = now
        await credits_svc.use_alert_searches(db, tenant_id, told_of)
        await db.commit()
        return sent


# ── "Not for me": the alert learns from one tap ─────────────────────

_COMMON = {"work", "works", "tender", "supply", "providing", "various", "under", "from", "with", "including", "district", "block",
           "village", "gram", "panchayat", "division", "office", "near", "year", "part", "construction", "other", "their", "this"}


def words_to_leave_out(title: str) -> list[str]:
    """Up to six telling words of a title, for the person to tick."""
    words = re.findall(r"[^\W\d_]{4,}", title or "")
    out = list(dict.fromkeys(w.lower() for w in words if w.lower() not in _COMMON))
    if re.search(r"\bsupply\b", title or "", re.I):
        out.insert(0, "supply")
    return out[:6]


def learn(filters: dict[str, Any], reason: str, *, value: float | None, state: str | None, words: list[str]) -> tuple[dict[str, str], str]:
    """(the alert's new filters, what changed in words). Raises ValueError when the answer cannot change it."""
    f = dict(filters or {})
    lo, _, hi = (f.get("value") or "-").partition("-")
    if reason in ("too_big", "too_small") and value:
        edge = str(int(value))
        # The email may be weeks old and the range narrower by now: an answer only ever narrows it.
        low, high = _num(lo), _num(hi)
        if reason == "too_big":
            f["value"] = f"{lo}-{hi if high is not None and high < int(value) else int(value) - 1}"
        else:
            f["value"] = f"{lo if low is not None and low > int(value) else int(value) + 1}-{hi}"
        said = f"nothing {'of' if reason == 'too_big' else 'up to'} {_fmt_inr(float(edge))}{' or more' if reason == 'too_big' else ''}"
    elif reason == "place" and state:
        if f.get("state") == state or state in items_of(f.get("more_states")):
            raise ValueError("You chose this state in the alert. Open the alert to change it.")
        f["not_states"] = ", ".join([*items_of(f.get("not_states")), state])
        said = f"nothing from {state.replace('-', ' ').title()}"
    elif reason == "work" and words:
        f["not_words"] = ", ".join([*items_of(f.get("not_words")), *words])
        said = "nothing with " + ", ".join(f"“{w}”" for w in words)
    else:
        raise ValueError("Choose what does not fit.")
    return validate_filters(f), said
