"""The first three blog articles. Runs once: later edits and deletions in Admin are kept.

Figures come from the Manual for Procurement of Works (Second Edition, 2025), Rule 170 of the General Financial
Rules 2017 and the FAQ on the Public Procurement Policy for MSEs (25 March 2022).

Revision ID: 0025_first_blog_articles
Revises: 0024_closed_accounts
"""
import math
import uuid
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from alembic import op

revision = "0025_first_blog_articles"
down_revision = "0024_closed_accounts"
branch_labels = None
depends_on = None

ELIGIBILITY = """
Preparing a bid takes days. Finding out that you are not eligible should take ten minutes. Open the tender notice, go to the eligibility or pre-qualification section, and check these five things in this order.

## 1. Similar work

Check this first, because it is the hardest to fix. The central government's works manual suggests that a bidder should have finished one of these in the last seven years:

- Three similar works, each worth at least 40% of the estimated cost
- Two similar works, each worth at least 50%
- One similar work worth at least 80%

Many CPWD-style notices ask for 60% instead of 50% for the two-work option, so use the figure in your tender.

For a tender of Rs 2 crore, that means three works of Rs 80 lakh, two of Rs 1 crore (Rs 1.2 crore at 60%), or one of Rs 1.6 crore.

> Older work may count for more than its bill value. The manual adds 7% simple interest for each year since completion. A work of Rs 70 lakh finished three years ago then counts as Rs 84.7 lakh. Use this only if your tender says so.

Read how the tender defines "similar". A building contract may not count for a road tender, however large it was.

## 2. Turnover

The usual test is average yearly turnover over the last three financial years, of at least 30% of the estimated cost. For a tender of Rs 2 crore, the average must be Rs 60 lakh.

Add the three years and divide by three. One weak year does not fail you if the average is enough. Check which years the tender names, and have a CA certificate for exactly those years.

## 3. Registration and class

Some tenders are open only to contractors enlisted with a department, in a certain class. Check three things on your enlistment: the class, the type of work and the expiry date.

## 4. Money in hand

Look for a solvency certificate, net worth, working capital or bid capacity. A solvency certificate comes from your bank and can take several days, so ask for it early. Check how old the certificate is allowed to be.

## 5. Dates

Note the last date to submit, the pre-bid meeting, and the last date to ask questions. If a clause is unclear, ask in writing before that date. After the bid opens it is too late.

## If you fall short

- See if the tender allows a joint venture. Usually only your own share of a joint work counts.
- If you are a startup recognised by DPIIT, look for a relaxation in turnover and experience.
- If neither helps, leave this tender. The days you save can go into one you can win.

The figures here are common practice, from the Manual for Procurement of Works, Second Edition, 2025 (Ministry of Finance). Departments can set their own, so the tender document always decides.
"""

EMD = """
Earnest money (EMD, also called bid security) is usually 2% to 5% of the estimated value. On a tender of Rs 1 crore, that is Rs 2 lakh to Rs 5 lakh locked until the result. Small firms can often skip it, but not always. Claiming it wrongly can cost you the bid.

## Who is exempt

Rule 170 of the General Financial Rules exempts these bidders in central government tenders:

- Micro and small enterprises (MSEs), as defined in the MSE procurement policy
- Startups recognised by DPIIT
- Firms registered with the Central Purchase Organisation or with the ministry or department that is buying

## Who is not exempt under the MSE policy

- Medium enterprises. The policy is for micro and small firms only.
- Traders, distributors and sole agents. It is for firms that make the goods or provide the service themselves.
- Works contracts. The ministry's own FAQ says the policy does not cover them.

> If you are a civil contractor, do not assume that your Udyam certificate removes the EMD. Some works tenders give the exemption anyway and many do not. Look for the sentence in the EMD clause.

## State tenders are different

The central policy does not bind state departments or state companies. Many states have their own rules for small firms, often with their own conditions. Read the EMD clause each time, even if the same kind of tender was exempt elsewhere.

## How to claim it

- Attach your current Udyam registration certificate. The old Udyog Aadhaar is no longer valid.
- Check that the certificate says micro or small, and shows manufacturing or services.
- Startups should attach the DPIIT recognition certificate.
- Sign the bid securing declaration if the tender has one. It says you will not withdraw your bid. Breaking it can get you barred from bidding for a time.

An exemption claimed without proof is treated as no EMD, and the bid can be rejected.

## What you still have to pay

The exemption covers EMD only. If you win, you still give the performance security, and there is no MSE exemption for that. Keep this money ready before you bid.

## Getting your EMD back

If you paid and did not win, the rules say the money should come back within 30 days of the contract being awarded. In a two-cover tender, if you fail the technical stage, it is 30 days from that result. Winners get it back after giving the performance security.

Note the date, and write to the department if the money has not come.

Sources: Rule 170, General Financial Rules 2017, and the Ministry of MSME's FAQ on the Public Procurement Policy for MSEs (25 March 2022). The tender document always decides, so read its EMD clause before you bid.
"""

REJECTED = """
Most tenders are opened in two stages. Papers first, price later. If your papers fail, nobody sees your price. These seven mistakes are easy to make and easy to avoid.

## 1. EMD missing, or exemption without proof

If you pay, upload the receipt or a scan of the instrument, and send the original if the tender asks for it. If you are exempt, attach the certificate that proves it.

## 2. A form that is unsigned or changed

Use the tender's own format, word for word. Fill every blank. Sign where it asks, and attach the authority letter or power of attorney if someone else signs for the firm.

## 3. Bid validity shorter than asked

If the tender asks for 120 days and your letter says 90, the bid can be rejected for that alone. Watch for this when you copy an old letter.

## 4. Conditions added to the bid

Lines such as "GST extra" or "subject to site visit" can make your bid conditional. If you disagree with a term, raise it before the last date for questions, not in the bid.

## 5. Scans that cannot be read

An unreadable certificate can count as a missing one. Open each file after scanning and read the dates, amounts and seal on the screen.

## 6. Price shown in the technical cover

In a two-cover tender, keep the price only in the financial cover. Check letters, the bill of quantities and file names for any amount you have quoted.

## 7. Papers dated too late

> The 2025 works manual says certificates made, signed or issued after the bid opening date are not accepted, even if they describe older work.

Get completion certificates, CA certificates and affidavits before you submit.

## Can you fix a missing paper later?

Sometimes, but do not count on it. The department may ask once for a paper that already existed when bids were opened, such as a PAN or GST certificate. It does not have to ask. If it does, reply before the date it gives, or the bid can be rejected.

## A check for the last evening

- Every paper on the tender's list is there, in the same order
- Every form is signed and dated
- EMD or exemption proof is attached
- Validity matches the tender
- No price in the technical cover
- All corrigenda are read, and the signed copy is added if asked
- The digital signature works, and the bid goes in a day early

Portals get slow in the last hours, and a late bid is not accepted.

Source: Manual for Procurement of Works, Second Edition, 2025 (Ministry of Finance), chapters 4 and 6. Each tender has its own rules, so check its list of documents first.
"""

# The newest is shown first.
POSTS = [
    ("tender-eligibility-check-five-things", "Are you eligible for this tender? Five things to check first",
     "Similar work, turnover, registration, money in hand and dates: a ten-minute check before you spend days on a bid.",
     "Eligibility", ELIGIBILITY),
    ("emd-exemption-for-msme-who-gets-it", "EMD exemption for small firms: who gets it and who does not",
     "A Udyam certificate does not always remove the EMD. See who is exempt, where it does not apply and how to claim it.",
     "EMD", EMD),
    ("why-bids-get-rejected-technical-stage", "Seven mistakes that get a bid rejected before the price is opened",
     "Most of them are about papers, not about your work. Use this list on the evening before you submit.",
     "Bid documents", REJECTED),
]


def upgrade() -> None:
    now = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    add = sa.text(
        "INSERT INTO blog_posts (id, slug, title, excerpt, content, category, author_name, read_time_minutes, status, published_at, created_at, updated_at) "
        "VALUES (CAST(:id AS uuid), :slug, :title, :excerpt, :content, :category, 'BidBharo Team', :minutes, 'published', :at, :at, :at) "
        "ON CONFLICT (slug) DO NOTHING"
    )
    for n, (slug, title, excerpt, category, content) in enumerate(POSTS):
        content = content.strip()
        op.get_bind().execute(add, {"id": str(uuid.uuid4()), "slug": slug, "title": title, "excerpt": excerpt, "content": content, "category": category,
                                    "minutes": max(1, math.ceil(len(content.split()) / 200)), "at": now - timedelta(minutes=n)})


def downgrade() -> None:
    op.get_bind().execute(sa.text("DELETE FROM blog_posts WHERE slug = ANY(:slugs)"), {"slugs": [p[0] for p in POSTS]})
