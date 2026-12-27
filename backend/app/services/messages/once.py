"""
Nobody gets the same message twice, also when two jobs run at the same time or one stops half-way:
  locks()          Postgres locks, held until the block ends and given back by Postgres when the process dies
  *_told()         who already got a message, read from the logs (email_logs, whatsapp_logs)
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime

from sqlalchemy import select, text

from app.models import EmailLog, WhatsAppLog

NOT_SENT = ("failed", "not_configured", "held_out")
WAIT_SECONDS = 5


class Locks:
    def __init__(self, db) -> None:
        self._db = db

    async def take(self, key: str) -> bool:
        """False: another run has it now."""
        return bool((await self._db.execute(text("SELECT pg_try_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": key})).scalar_one())

    async def wait(self, key: str) -> None:
        while not await self.take(key):
            await asyncio.sleep(WAIT_SECONDS)


@asynccontextmanager
async def locks():
    """On a connection of its own: the caller's commits do not let go of them."""
    from app.services.jobs import _session
    async with _session() as db:
        # Some hosts cut a connection that waits in a transaction for five minutes; a digest can take longer.
        await db.execute(text("SET LOCAL idle_in_transaction_session_timeout = 0"))
        yield Locks(db)


async def was_mailed(db, template_type: str, related_id: str) -> bool:
    return (await db.execute(select(EmailLog.id).where(
        EmailLog.template_type == template_type, EmailLog.related_id == related_id, EmailLog.status.notin_(NOT_SENT)).limit(1))).first() is not None


async def was_whatsapped(db, related_id: str, user_id) -> bool:
    return (await db.execute(select(WhatsAppLog.id).where(
        WhatsAppLog.related_id == related_id, WhatsAppLog.user_id == user_id, WhatsAppLog.status != "failed").limit(1))).first() is not None


async def last_told(db, kind: str, since: datetime) -> tuple[dict[tuple[str, str], datetime], dict[tuple[str, str], datetime]]:
    """
    (company, person) -> when they were last sent this daily summary, by email and on WhatsApp. A summary holds all that
    was open at that moment, so what was noted before it has reached the person.
    Emails carry `{kind}:{company}:{person}:{time}` as related_id, WhatsApp messages `{kind}:{day}:{company}`.
    """
    mail: dict[tuple[str, str], datetime] = {}
    for related in (await db.execute(select(EmailLog.related_id).where(
            EmailLog.template_type == kind, EmailLog.related_id.like(f"{kind}:%"), EmailLog.created_at >= since,
            EmailLog.status.notin_(NOT_SENT)))).scalars():
        _, company, person, at = related.split(":", 3)
        mail[company, person] = max(datetime.fromisoformat(at), mail.get((company, person), datetime.min))
    chat: dict[tuple[str, str], datetime] = {}
    for related, person, at in (await db.execute(select(WhatsAppLog.related_id, WhatsAppLog.user_id, WhatsAppLog.created_at).where(
            WhatsAppLog.related_id.like(f"{kind}:%"), WhatsAppLog.created_at >= since, WhatsAppLog.status != "failed"))).all():
        key = (related.rpartition(":")[2], str(person))
        chat[key] = max(at, chat.get(key, datetime.min))
    return mail, chat
