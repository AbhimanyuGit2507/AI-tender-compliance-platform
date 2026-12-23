"""A closing time is Indian time from the notice to the screen; a date without a time is open the whole day."""
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.database import db_session
from app.core.deadlines import closes, closing_iso, closing_text, now_india, parse_closing, still_open
from app.models import Tenant, Tender


def test_what_the_api_and_letters_say():
    at = datetime(2027, 1, 15, 15, 0)
    assert closing_iso(at) == "2027-01-15T15:00:00+05:30" and closing_text(at) == "15 Jan 2027, 15:00 IST"
    day = datetime(2027, 1, 15)
    assert closing_iso(day) == "2027-01-15" and closing_text(day) == "15 Jan 2027" and closes(day).hour == 23
    assert closing_iso(None) is None and closing_text(None) is None


def test_feed_times_become_indian_time():
    assert parse_closing("2027-01-15T09:30:00.000Z") == datetime(2027, 1, 15, 15, 0)
    assert parse_closing("2027-01-15T15:00:00+05:30") == datetime(2027, 1, 15, 15, 0)
    assert parse_closing("soon") is None and parse_closing(None) is None


@pytest.mark.asyncio
async def test_a_date_only_tender_stays_open_on_its_last_day_and_a_closed_one_does_not():
    tenant = uuid.uuid4()
    today = datetime.combine(now_india().date(), datetime.min.time())
    async with db_session() as db:
        db.add(Tenant(id=tenant, name="T"))
        await db.flush()
        for title, at in (("today", today), ("yesterday", today - timedelta(days=1)), ("an hour ago", now_india() - timedelta(hours=1)),
                          ("in an hour", now_india() + timedelta(hours=1))):
            db.add(Tender(tenant_id=tenant, title=title, closing_at=at))
        await db.commit()
        got = (await db.execute(select(Tender.title).where(Tender.tenant_id == tenant, still_open(Tender.closing_at)))).scalars().all()
    assert set(got) == {"today", "in an hour"}
