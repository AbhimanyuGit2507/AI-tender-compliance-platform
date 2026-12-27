"""
Every automatic message, in one list. The admin panel shows this list; email_service and whatsapp_service ask it
before each send. `key` is the template_type written to email_logs.

  account   sign-in codes, receipts, invites: always sent, cannot be switched off
  service   about tenders, papers and money the person already has here: on until they switch it off
  marketing tips and offers: only to people who said yes, inside the sending hours, a few a week at most
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Message:
    key: str
    name: str
    purpose: str                    # account | service | marketing
    when: str
    stream: str | None = None       # the choice in Settings that covers it (prefs.STREAMS)
    whatsapp: str | None = None     # WhatsApp template name
    # Editable words. None: the message is made from the tender's own data.
    text: dict[str, str] | None = None
    variables: tuple[str, ...] = field(default=())
    goal: str | None = None         # what the message is for: tender | paper | alert | use | pay


def _t(subject: str, heading: str, body: str, button: str, path: str) -> dict[str, str]:
    return {"subject": subject, "heading": heading, "body": body, "button": button, "path": path}


MESSAGES: tuple[Message, ...] = (
    # ── Account ──
    Message("otp", "Sign-in code", "account", "Someone asks for a code", whatsapp="otp_verification"),
    Message("password_reset", "Password reset code", "account", "Someone asks to reset a password"),
    Message("login_alert", "New sign-in", "account", "A sign-in from a new device"),
    Message("payment_invoice", "Payment receipt", "account", "A payment is received"),
    Message("team_invite", "Team invite", "account", "Someone is invited to a company"),
    Message("opt_in_confirmation", "Newsletter confirmation", "account", "Someone asks for the newsletter"),
    Message("welcome", "Welcome", "account", "A new account"),
    # ── Service ──
    Message("tender_digest", "New tenders for an alert", "service", "Morning, afternoon or Mondays, as each alert is set",
            "tender_alerts", "tender_digest_alert", goal="use"),
    Message("reminders", "Deadlines and papers", "service",
            "Morning: tender closing in 7, 3, 1 days or today, papers and guarantees expiring, EMD to ask back, result to record",
            "deadlines", "deadline_reminder", goal="use"),
    Message("weekly_summary", "Week ahead", "service", "Mondays, to owners and admins", "weekly_summary"),
    Message("tender_ready", "Tender has been read", "service", "A tender finishes reading", "updates", "tender_ready_alert", goal="use"),
    Message("corrigendum_alert", "Corrigendum", "service", "An uploaded corrigendum changes a tender", "updates", "corrigendum_alert"),
    Message("bid_package_ready", "Bid file ready", "service", "A bid file is made", "updates", "bid_package_ready"),
    Message("prebid_queries", "Pre-bid queries drafted", "service", "Draft queries are ready", "updates"),
    Message("low_credits", "Credits running low", "service", "The balance falls below the limit, at most once a week", "updates",
            "low_credits_alert", goal="pay"),
    # ── Marketing ──
    Message("lifecycle_day1", "No tender yet", "marketing", "1 to 3 days after joining, no tender added", "tips", goal="tender",
            variables=("name",), text=_t(
                "Which tender are you looking at this week?",
                "Bring the tender you are looking at, {name}",
                "Upload its PDF, or pick a live one on Find tenders.\n"
                "You get the value, EMD, closing date and the main conditions, each with its page number.\n"
                "The first tender you read each day is free.",
                "Read a tender", "/tenders")),
    Message("no_alert", "No tender alert yet", "marketing", "2 to 10 days after joining, no alert set", "tips", goal="alert",
            variables=("name", "suggestion"), text=_t(
                "Stop searching portals every morning",
                "Let the tenders come to you",
                "Tell us your work and your state once. New tenders that match arrive by email, with a free estimate of whether you qualify.\n"
                "{suggestion}\n"
                "Leave out the words you never want, such as supply or auction.",
                "Set my alert", "/find?alert=new")),  # Find opens the alerts page; it exists on every version of the site
    Message("lifecycle_day3", "Company papers missing", "marketing", "3 to 7 days after joining, fewer than 3 papers or details", "tips", goal="paper",
            variables=("name", "done"), text=_t(
                "Your company profile: {done} of 3 basics added",
                "Three details make every check your own",
                "Add your GST or PAN, your turnover for 3 years and one completed work.\n"
                "After that, every tender in your list shows whether you are likely to qualify, free.\n"
                "Upload your letterhead once and each bid form uses it.",
                "Finish my profile", "/company/documents")),
    Message("read_no_check", "Read but not checked", "marketing", "A day after a tender is read, still open for 2 days or more, not checked", "tips", goal="use",
            variables=("tender", "closing", "credits"), text=_t(
                "Can you bid for this? {tender}",
                "You have read it. Next: do you qualify?",
                "{tender}\n"
                "It closes on {closing}.\n"
                "The eligibility check compares each condition with your company papers and lists what is missing. It uses 25 credits. You have {credits}.",
                "Check eligibility", "/tenders/{tender_id}/eligibility")),
    Message("lifecycle_day7", "Welcome credits unused", "marketing", "7 to 14 days after joining, credits untouched", "tips", goal="use",
            variables=("name", "credits"), text=_t(
                "Your {credits} credits are still here",
                "You have {credits} credits to use",
                "Choose a live tender, read it, and check whether you qualify. You do not need to pay for this.",
                "Find a tender", "/find")),
    Message("abandoned_checkout", "Payment not finished", "marketing", "A day after a payment is started and not finished", "tips", goal="pay",
            variables=("plan", "amount"), text=_t(
                "Your {plan} payment did not go through",
                "Nothing was charged",
                "Your payment of ₹{amount} for {plan} was not completed.\n"
                "If something went wrong, reply to this email and we will help. Credits stay valid for 12 months.",
                "Try again", "/billing")),
    Message("win_back", "Not seen for a month", "marketing", "30 days without a visit, once in 60 days", "tips", goal="use",
            variables=("name", "alerts"), text=_t(
                "Still bidding this season?",
                "It has been a month, {name}",
                "{alerts}\n"
                "If tenders are not on your mind now, do nothing. We will write less from here.",
                "See new tenders", "/find")),
    Message("monthly_roi", "Month in numbers", "marketing", "First of the month, to companies with tenders", "tips",
            variables=("read", "credits", "guides"), text=_t(
                "Last month: {read} tenders read",
                "Your month on BidBharo",
                "Tenders read last month: {read}.\nCredits left: {credits}.\n{guides}",
                "Open my tenders", "/tenders")),
    Message("broadcast", "Campaigns", "marketing", "When you send or schedule one", "news", "offer_update"),
)

BY_KEY = {m.key: m for m in MESSAGES}
BY_WHATSAPP = {m.whatsapp: m for m in MESSAGES if m.whatsapp}
MARKETING_KEYS = tuple(m.key for m in MESSAGES if m.purpose == "marketing")


def is_essential(template_type: str) -> bool:
    """Account messages, and any message this list does not know: never held back."""
    m = BY_KEY.get(template_type)
    return m is None or m.purpose == "account"
