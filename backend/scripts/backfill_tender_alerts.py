"""
One-off (PLAN-4 A4): users who turned on an email digest for a saved search clearly want tender alerts, even if
the old signup tied that consent to marketing. Sets users.tender_alerts_opt_in = true for every user with at least
one saved search whose email_digest is true. Marketing consent is not touched.

    python scripts/backfill_tender_alerts.py            # dry run: print how many users would change
    python scripts/backfill_tender_alerts.py --apply    # write
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import text  # noqa: E402

from app.core.database import get_session_factory  # noqa: E402

WHERE = """
    tender_alerts_opt_in IS NOT TRUE
    AND EXISTS (SELECT 1 FROM saved_searches s WHERE s.user_id = users.id AND s.email_digest IS TRUE)
"""


async def main(apply: bool) -> None:
    async with get_session_factory()() as db:
        n = (await db.execute(text(f"SELECT count(*) FROM users WHERE {WHERE}"))).scalar_one()
        print(f"{n} users with a digest search but tender alerts off")
        if apply and n:
            await db.execute(text(f"UPDATE users SET tender_alerts_opt_in = true WHERE {WHERE}"))
            await db.commit()
            print(f"updated {n} users")
        elif not apply:
            print("dry run: nothing written (use --apply)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true")
    asyncio.run(main(parser.parse_args().apply))
