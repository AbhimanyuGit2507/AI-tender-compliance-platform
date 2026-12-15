"""
One-off (PLAN-4 A3, S0 deploy): old OTP emails stored the code in email_logs.subject. Replace every stored OTP
subject with the fixed one. Idempotent.

    python scripts/scrub_otp_subjects.py            # dry run
    python scripts/scrub_otp_subjects.py --apply    # write
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy import text  # noqa: E402

from app.core.database import get_session_factory  # noqa: E402

SUBJECT = "Your BidBharo sign-in code"
WHERE = "template_type = 'otp' AND subject <> :s"


async def main(apply: bool) -> None:
    async with get_session_factory()() as db:
        n = (await db.execute(text(f"SELECT count(*) FROM email_logs WHERE {WHERE}"), {"s": SUBJECT})).scalar_one()
        print(f"{n} OTP log rows carry an old subject")
        if apply and n:
            await db.execute(text(f"UPDATE email_logs SET subject = :s WHERE {WHERE}"), {"s": SUBJECT})
            await db.commit()
            print(f"updated {n} rows")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--apply", action="store_true")
    asyncio.run(main(parser.parse_args().apply))
