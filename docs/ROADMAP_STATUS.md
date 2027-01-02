# BidBharo roadmap status

Tracks the plan in `docs/audit-2026-12/README.md` §10. Updated 2026-12-28.

## Business rules (decided)

| Rule | Why |
|---|---|
| Pay per tender stage: read 15, eligibility 25, bid file 60, question 1 credit | Contractors bid tender by tender. Price follows the decision they are making, not a monthly seat. |
| Language support for a tender whose notice is in Hindi, Marathi, Gujarati, Tamil, Telugu, Kannada, Malayalam, Bengali, Punjabi, Odia or Assamese costs 20% more: read 15+3, eligibility 30, bid file 72. The 3 credits are their own ledger line (`language_read`), and that line is what makes the later stages cost more. English tenders cost what they did | Reading these notices well costs more (page reading, second pass for figures). 20% is a starting value; profit per tender is still to be reviewed. |
| Nothing is read in another language, or charged for it, before the user agrees. The language is found from the file; the user can also choose it at upload. A wrong choice asks to switch, which is free (at most 3 times a tender) | Consent before extra cost. Each switch is a new read that we pay for. |
| If a language was chosen and the notice is in English, or reading in the language fails, the extra comes back by itself. A failed re-read keeps the earlier reading | Same rule as every failed stage. |
| The free daily read covers the 15 credits, not the 3 for language support | The free read must not become the most expensive one. |
| Language packs (₹239/120, ₹599/600, ₹1,199/1,800) are the ordinary packs plus 20% in price and credits. Credits are the same kind everywhere. They are shown in Billing and on the public pricing page (`GET /api/plans?languages=true`) | One wallet; a pack buys the same number of tenders in either form. |
| Each stage is paid once per tender. Re-running a paid stage is free | No penalty for updating company papers and checking again. |
| First tender read each IST day is free | Lets a contractor test on a real NIT before paying. |
| Company setup is free, including document reading (capped at 30 documents a day) | A complete profile is what makes the eligibility verdict useful, so setup must not cost anything. The cap bounds AI cost. |
| Paid results are never shown before payment (enforced on the server) | The verdict is the product. Leaking it free removes the reason to pay. |
| A failed stage is never charged. Credits come back automatically | Trust is the main barrier for first-time buyers. |
| Listing saved searches never calls the tender feed; the "N new" badge is what the last morning digest found | A badge must not cost a billed call on every page load. Opening a search runs Find, under the daily cap. |
| Discovery pre-qualification stays free, labelled as an estimate | It is the hook that turns browsing into a paid read. |
| Viewing a live tender (title, description, document list) is free. Downloading its documents costs 10 credits once per tender, charged only when a file is delivered; re-downloads are free | A contractor can judge a tender before paying anything. Design: `docs/superpowers/specs/2026-12-16-tender-view-download-design.md` |
| The 10 download credits count toward one read of the same tender (15 becomes 5). A read includes the downloads once its analysis succeeds. An incomplete set is charged only after the user agrees | Analysing never costs more for having downloaded first, and nobody pays for files they did not expect to miss |
| A tenant that has never bought credits gets 3 lifetime imports from live tenders, then 402 `import_trial_used`. Self-uploaded PDFs keep the daily free read | An import costs real money (about Rs 6); an upload does not. A failed, refunded import gives its slot back, at most 3 times ever (6 billed imports at most). |
| Company roles: owner, admin, member, viewer. Viewers can't spend credits or change anything; only owners and admins buy, invite, remove people and delete. `users.role` is the platform role (admin panel) and is separate | A client's staff must not be able to spend or delete by accident. |
| The 25 welcome credits come once the owner's email is confirmed: by signing in with a code or Google, or, after a password sign-up, with a code from Billing (`/api/auth/email/confirm`) | Otherwise free credits could be farmed with made-up addresses. |
| A person can own up to 25 companies. Added companies get no welcome credits and share the creator's free allowances | Otherwise free reads could be farmed by adding companies. |
| A person can download everything stored about them and their companies, and delete their account, under Settings (`services/account_export.py`, `services/account_close.py`). Deleting needs the password or an emailed code, closes every company they own and removes its files; unused credits end without a refund (`credits.close_wallet`). Only payments, invoices and ledger entries stay, under a company without a name. Results that were not paid for are left out of the download | The privacy policy promises it, and the DPDP Act gives the right. Paid orders must be kept for tax. |
| Someone who deletes the account and signs up again with the same email within a year gets no second welcome credits (`closed_accounts` keeps a code made from the email) | Otherwise deleting would be a way to get free credits. |
| No credit lasts longer than a year: bought, welcome or given by an admin (`credit_lots.CREDIT_DAYS`). The ones that end first are used first; the owner is warned 30 and 7 days before | Decided 29 December 2026. Before that welcome credits and admin grants had no end. |
| Credits can move only between companies owned by the same person, keep their expiry date, and welcome credits don't move | Same reason. |
| A payment that is refunded or disputed takes its credits back in proportion. If they were already used, the rest is recorded as credits owed and shown, not collected automatically | The balance never goes negative. |
| Tender alerts by purchase: a number of searches to use within 12 months. 100 credits: 10; 500: 50; 1,500: 100 (`credits.ALERT_RULES`). An alert takes one search in each state every time it runs; a search that fails takes none. Packs add up, the oldest is used first, and companies of one owner share. Annual pass: 15 searches a day all year (`credits.PASS_SEARCHES`), of its company alone; an alert that also runs in the afternoon takes two. When a pack is used up its owner is told and the first alert goes on at the free pace. Signup bonus and admin grants do not count. Searching on Find tenders has its own daily limit and does not use them | Decided 29 December 2026: the searches of a pack should cost about 5% of its price (Rs 0.59 each with GST). Before that a Rs 199 pack could cost Rs 92 in searches. |
| A tenant that has never bought (or not for 12 months, or has used all its searches) gets its first alert: every morning for its first 14 days, then once a week, from a daily number of paid searches shared by all of them (10 by default, Rs 5.90 a day at most; Admin > Messages) | An alert is what brings a person back. The free ones have a fixed ceiling and those who waited longest go first. |
| New tenders on WhatsApp: at most 2 a week with a pack while it has searches left, one a day with the pass, none unasked for free companies. Anyone with a proved number can write NEW and gets the matches of the last 7 days, without a paid search | Meta counts a saved-search alert as marketing: Rs 1.02 with GST against Rs 0.14 for a deadline or a reply. |
| An alert that cannot reach anybody (address bounced, channel switched off) rests and takes no search; a message that failed takes none either | Nobody pays for a message that never arrived. |
| After a part refund the pack keeps its tender-alert searches in proportion to what was kept. An annual pass bought for one company gives no searches to the owner's other companies | The searches belong to the money paid. |
| A person joins a company by invitation only after confirming their own email | Otherwise an account opened with somebody else's address could read that company's papers. |
| New tenders and offers on WhatsApp stop at 80% of the monthly budget | The rest is kept for deadlines. |
| Tips, offers, campaigns and the newsletter go only to people who said yes, inside the sending hours, at most 2 a week per person. Alerts, deadlines and account mail are not held back by this. A person's choice per kind and channel always wins | Too many messages end in the spam folder, and then the deadline reminder is lost too. |
| An offer goes by WhatsApp only to a number proved by a message from it (`START <code>`) | Nobody can sign up somebody else's phone. |
| A question the tender does not answer is free, and so is one that fails | Nobody pays for "not found". |
| Only facts the user typed or confirmed count, in matching, eligibility and forms. What the AI reads from a paper waits for confirmation | A guessed year or amount in a verdict or a form can lose a bid. |
| After a paid eligibility check an AI may explain clause words our rules could not place. It is labelled as an AI reading, costs nothing extra and never changes a status, the verdict or credits (`services/clause_reader.py`) | Rules cannot cover all wording, but a guess must not decide a bid. |
| A corrigendum changes nothing until the user accepts it. Accepting re-runs a paid eligibility check for free | The user must see what changed. |
| A tender's closing time is Indian time (`app/core/deadlines.py`). A date without a time is open until the end of that day | Every other timestamp is UTC; mixing them moved deadlines by 5½ hours. |
| The price goes in its own cover unless the tender plainly says one cover (`services/bidpack/covers.py`) | A needless second cover costs nothing; a price among the technical papers gets the bid rejected. |
| The bid file lists tender lines that ask for something and have no paper. "Ready to submit" waits until the user has settled each one, and every warning a bid can be rejected for | The app does not find every paper, and it must say so. |
| A new version of the eligibility or bid file rules marks older results by itself: open tenders are re-checked for free, bid files ask for a free update | An old wrong answer must not stay on the screen after the rule is fixed. |
| The server refuses the first charge for an eligibility check when the company has no turnover, completed work, net worth or solvency (bid file: no GSTIN and no PAN), until the user says they want it anyway (`no_company_papers`, `credits.require_papers`). No button spends eligibility or bid file credits on one click: a dialog states the price and the balance first | A new user paid for a check that had nothing to compare with. |
| Every fact the first read leaves blank is looked for once more on all pages (`services/second_look.py`), as part of the read. For older reads the user starts it, free (`POST /api/tenders/{id}/look-again`). What stays blank is shown as "not found", never as "not in the document" | On the free AI plan the first read sends only the most promising pages to the AI, so facts further back were reported missing. |
| Finding words in a tender's pages is free (`GET /api/rag/{id}/find`); an answer from Ask costs 1 credit | Looking something up in one's own file must not cost anything. |
| A tender deleted before any of its files was read gives its read back (credits, or the free read), and its queued files are not read | Nobody pays for a read that was never delivered. |
| An import that brings no tender notice is refunded, even when a BOQ arrived. We wait about 7 minutes for the portal first, and the import can be repeated into the same tender | A BOQ alone has no dates, amounts or conditions. |
| The first eligibility check is refused without a charge (409 `tender_not_ready`, `no_conditions`) while the tender is unread or states no condition. Repeating a paid check always works | There is nothing to check, so nothing to pay for. |
| New dates, EMD, estimate and tender fee in a corrigendum are also found by rule (`services/corrigendum_rules.py`), and an AI answer that is no list of changes is asked again. If the file could not be checked in full, it says so and the eligibility answer stays open | "No changes found" must never mean "the AI did not answer". |
| Accepting "this tender is cancelled" sets the tender to Cancelled, stops its reminders and makes the EMD due back | The money must be asked for. |
| A file of the tender that was not read keeps the eligibility answer open and is named there | Conditions can stand in it. |
| "Replace BOQ" replaces, and the same BOQ in two files counts once. Typed rates move to the new lines. Two different lots are both kept | A price counted twice loses the bid. |
| A corrigendum is compared only after every notice of the tender has been read | Otherwise accepting a change leaves the old condition active. |
| One tap confirms only the details that are complete, replace nothing already saved, and are not contradicted by another paper; the rest are confirmed one by one | Setup must be quick, but a doubtful figure must still be looked at. |
| We never make up a company name. Without one, Today asks for it | It is printed on bid papers. |
| Every open payment order of the last 7 days is checked with Razorpay every 10 minutes (`services/open_orders.py`), and "your payment didn't finish" is never sent for an order that may be paid | A closed window or a lost webhook must not cost anyone their credits. |
| Final check before submission is included in the bid file stage | One price for "ready to submit"; no surprise add-ons. |
| The free read without an account shows a date, an amount, an authority or a requirement only when the notice says it (`services/guest_read.py`). When the AI does not answer, the rules' dates and amounts are shown, the missing part is named and the free read is given back. A file that is no tender does not use it up | It is the first thing a new customer sees, and it must be as careful as the paid read. |
| A visitor's tender is read in full as soon as they have an account, with the free read of the day. If that is used, the tender page offers the read with its price (`services/read_start.py`) | Nobody pays without saying yes, and nobody finds a tender that never opens. |
| Our copy of a portal tender is deleted 60 days after it was last looked at, unless a company bought its documents or brought it in | Bought files must stay when the portal takes the tender down. |
| Companies of one person that never bought credits share one daily allowance of searches | Otherwise adding companies would multiply what we pay. |
| A returned annual pass ends that pass, and a renewal that waited behind it starts at once. Credits that had already expired are not taken again from other packs | A refund returns exactly what was bought. |
| The same work typed and read from its certificate is one work: confirming the paper replaces the typed one | Counted twice it could meet a condition that asks for two works. |

## Week 0: emergency (ops, owner: you)

| Item | Status |
|---|---|
| Move prod Postgres before **2026-12-19** (`pg_dump`, new managed DB, repoint `DATABASE_URL`) | Open |
| Brevo: allow the Render IP or turn off IP allow-listing; send a test OTP | Open |
| Set `RAZORPAY_WEBHOOK_SECRET`, `GOOGLE_CLIENT_ID`, `ADMIN_EMAILS`, `GEMINI_API_KEY`, `STORAGE_BACKEND=r2` on Render | Open |
| Buy ITR key (₹500 top-up), set `ITR_API_KEY`; email ITR for a written licence | Open |
| Expect one forced re-login: the `APP_SECRET_KEY` rename rotates the JWT key | Note |

## AI limits and waiting (24 December 2026)
- The free Groq plan allows about 8,000 tokens a minute and 200,000 a day **per model**, and counts the space reserved for the answer. `services/pace.py` learns the limit from the provider's answers; on a small account a tender is read in parts, spread over three models, and a retry continues from the answers already received. A larger plan is noticed by itself and long files go in big parts again.
- Reads on the free plan are slower (a 14-page notice with dense text takes about 3 minutes) and only a limited number fit in a day. A paid Groq plan, or a Gemini or OpenRouter key, removes both limits.
- Long work reports stage, share done and time left (`services/progress.py`, `GET /api/tenders/{id}/work`). It is kept in memory, so it starts again after a restart. In the UI use `Working` when there is a bar and `Thinking` when the length is unknown; never a bare spinner for AI work.
- A read that failed on our side can be started again from the tender page, without uploading the file.

## Tenders in Indian languages (24 December 2026)
- An English notice takes the path it always took: same prompts, same saved reads, same prices. Only a file whose text or script is found to be another language enters `services/tender_language.py`. Language reads are queued after ordinary ones and make room for them between pages.
- Order of work: language and script (`languages.py`) → old Hindi fonts to Unicode (`legacy_fonts.py`) → scans and scrambled pages by Sarvam if there is a key, else Tesseract on the server (`page_reader.py`), else the usual AI page reader → AI extraction with rules for the language → amounts and dates checked against the notice's own words (`language_read.py`, `tender_glossary.py`). Where the notice and the AI disagree, or a figure is unclear in a scan, the field stays open with a note. An amount written in number words we cannot work out, or a table whose headings stand above the figures, gives nothing rather than a part of the amount.
- Eligibility rules and search work on an English meaning of each clause (`meaning_en`); the quoted clause stays in the original and is verified like every other quote.
- Results in the reader's language (`services/translate.py`, `POST /api/tenders/{id}/localized`): free, for every tender, sentence by sentence and kept per company. A translation with a changed figure, a figure with another unit (thousand, lakh, crore, %, days, months, years), another month, morning for afternoon, a lost "not" (Hindi, Marathi, Gujarati), letters of a third script or a changed source mark is not used; that line stays in English. Quotes are never translated. The eligibility part needs the paid check.
- Ask answers in the 11 languages and Hinglish. Except for Hindi and Hinglish the answer is written and checked in English first, then translated under the same rules.
- Bid file: our cover letter and the declarations on blacklisting, relatives and deviations can be made in Hindi, Marathi or Gujarati (`services/bidpack/forms_local.py`, option `letter_language`, English unless chosen). The other forms stay in English and the pack says so. Papers a notice asks for in another language are found through the clause's English meaning; the tender's own words are cited.
- App screens in Hindi, Marathi and Gujarati, chosen in Settings or the account menu and kept on the device. English text is the key: write `tx('…')` (or `msg('…')` for a constant) and add it to `src/lib/messages/{hi,mr,gu}.json`; `src/lib/i18n.test.jsx` fails for a missing or left-over line. Public pages, Billing, Company, Find, EMD tracker, Admin and all text the server writes (rejection checks, errors) are in English.
- Sarvam was tried with real scans on 26 December 2026 (8 notices, 21 pages, 6 to 12 seconds a notice). Its own descriptions of seals, logos and signatures are left out (`sarvam.page_text`). If it fails, the server's own reader takes over.
- Open: `SARVAM_API_KEY` on the live server (and their written terms on how long they keep files; their documentation says 8 days), native speakers to check the wording of each language, a paid language reading with the live AI.

## Messages and alerts (27 December 2026)
- Every automatic message is in one list, `services/messages/catalog.py`. A new one needs an entry there; a test fails otherwise. `email_service` and `whatsapp_service` ask `messages/control.py` (admin switches, hours, limits), `messages/prefs.py` (the person's choices), `messages/limits.py` (hours, weekly limit, share kept back) and the list of addresses that bounced or complained before each send.
- A new tip or offer starts switched off (`EMAIL_OFF_BY_DEFAULT`) until the admin has read it.
- Alerts (`services/alerts.py`): words, words to leave out, up to 3 states, type, value, EMD, likely fit; twice a day, daily or Mondays. Each match says why it was sent, and "Not for me" teaches the alert. Suggestions come from the company's own works, state and turnover (`services/alert_ideas.py`), without AI or feed calls.
- Reminders (`services/reminders.py`): 7, 3, 1 and 0 days before closing as the person chose, with what is still to do; pre-bid meetings; papers, guarantees and EMD; a question about the result 15 days after closing. A listed tender can be followed without reading it (`services/watches.py`, 50 a person).
- Campaigns (`services/messages/campaigns.py`) run as a job, can be scheduled, stopped and continued, never write to a person twice, and compare buyers with the share kept back.
- Every yes and no is kept in `consent_events` with its source and wording. Links in messages use the fallback site while `PUBLIC_APP_URL` does not open this app (`messages/links.py`).
- Reports (`weekly_summary.py`, `monthly_report.py`) go to owners and admins under one choice, "Reports": the week ahead on Mondays, the month in numbers on the 1st (until the 3rd if the server slept), only to companies that did something.
- A closing date that moved is told the same morning (`services/watches.py`): for a followed tender the new date replaces the old one; for a company's own live tender, read again 3 days and 1 day before it closes, we only tell and change nothing.
- At 80% of the day's paid searches (`ITR_GLOBAL_DAILY_CALLS`) the admins get a notice, and an email with the next morning's reminders.
- Emails open an alert through `/find?alert=<id>`, which also works on an older web build.
- Open, all outside the code: a sender domain with SPF, DKIM and DMARC; the Brevo webhook address from Admin > Messages > Delivery; a WhatsApp Business number, approved templates and billing in rupees.

### Cost against pack price (29 December 2026)
Rupees for one customer over 12 months, every limit used in full. "Earned" is what is left of the pack after payment fee, AI and tender files. WhatsApp is the worst case: one message for every search.

| Pack | Searches | Their cost | Share of price | WhatsApp | Reminders, emails | All | Earned now (no GST) | Earned once GST-registered |
|---|---|---|---|---|---|---|---|---|
| Rs 199 | 10 | 6 | 3% | 10 | 17 | 33 | 187 | 157 |
| Rs 499 | 50 | 30 | 6% | 51 | 25 | 106 | 450 | 374 |
| Rs 999 | 100 | 59 | 6% | 102 | 39 | 200 | 865 | 712 |
| Annual pass Rs 4,999 | 15 a day | 3,230 | 65% | | | 3,601 | 4,844 | 4,081 |

The pass would stop earning at about 17 searches a day after GST. The day's cap of 600 searches is reached by 40 passes at full use. Not in the table: searching on Find tenders, up to 60 paid searches a day for a paying company (Rs 35 a day at most; results are shared for 15 minutes and tender details for 12 hours). A daily copy of all new tenders would cost about Rs 4,160 a month and needs the register's written licence first.

## End-to-end audit (27 December 2026)

The whole product was walked as a new customer and the code behind each feature was read for faults; about 50 were fixed.

- **Company papers:** all papers can be dropped at once. The server sorts them by what they say, reads scans and photos with Tesseract first (the vision model only when that is unclear), and proposes the details (`services/company_papers.py`, job `company_paper`, one at a time).
- **Reading:** an English notice with a few pages in an old Hindi font gets those pages in real Hindi, free. When a model breaks its JSON another model repairs it, then another one reads those pages anew. A model that has used up its day no longer hides that the others only want less text at a time.
- **Messages:** a campaign has one sender at a time and marks each person before sending; someone it was writing to when the server stopped is "unknown" and never written to again. Three days count from the real start; people without room are "late", the campaign is "Partly sent", and "Go on" tries failed and late people again. The old broadcast endpoint follows the same rules.
- **Reminders and digests** keep a record per person in `email_logs.related_id`; a restart repeats nobody, and late reminders use that day's wording. An alert with no channel shows its matches in the app only. Suspended companies get no tips, digests or reminders. Campaigns and newsletters go only to confirmed addresses.
- **Schedule:** a wrong hour in the settings is corrected and logged; one failing entry does not stop the others.
- **Stress test:** 25 companies at once, 12% of AI answers broken or refused, the server killed half-way: no job stuck, no double charge, ledger equal to wallet for every company.
- **Eligibility:** ways joined by "or" are one condition (`services/clause_choice.py`); a ladder of similar works that is still split disqualifies nobody while another way is met or may be. Lines nobody can meet or miss before bidding (terms after the award, advice, security deposit rates) and repeats leave the count, and papers to make with the bid stand apart (`services/clause_terms.py`). A condition that fails, or that the user answered, is never set aside.
- **Empty reads:** pages that plainly ask something but gave no condition are read again by another model. When a read still finds none, the app does not offer the paid eligibility check.
- **GSTIN:** the check character is tested when it is read or typed; a wrong one is never saved.
- **Open:** visitors behind Vercel may share a rate limit (`TRUSTED_PROXY_HOPS`; setting it to 2 would let anyone forge an address, a shared secret header is the safe way). Digests still go to unconfirmed addresses. The newsletter confirmation link works on opening, so a mail scanner can press it.

## Phase 1: trustworthy core

| Item | Status |
|---|---|
| Server-side metering, refunds, 402 shapes | Done |
| Security P0s (migrate theft, admin by email, Google `aud`, webhook, query-string tokens, `/storage`) | Done |
| Ingestion P0s (`.xls`, scanned PDF error and refund, model id, stale jobs) | Done |
| Paywall enforced on the server (no free eligibility after ingestion, locked endpoints return 402 `stage_locked`) | Done, verified live |
| Final check gated by the bid file stage; theater AI services disabled (410 `feature_unavailable`) | Done |
| Company document reads: free, capped at 30 a day (429 `daily_limit`) | Done |
| Server-side sign-out (`token_version`), suspended-account block; "Sign out of all devices" in Settings | Done, verified live |
| Durable Postgres job queue with restart recovery | Done |
| Alembic baseline and migrations as the only schema path (prod is stamped on first deploy; take a `pg_dump` first) | Done |
| Structured extraction with page and snippet verification; populate `clause_ref` | Done (rules read the notice first, the AI fills the rest, and each fact needs its words on the page) |
| Sentry (frontend and backend), per-tenant AI cost table | Next |
| Golden sets run by the test suite for reading, verdicts, Ask, header facts and bid files, including every blind set once it has been opened | Done |
| Blind tests on published tenders the rules had never seen (figures below) | Done without an AI key: rules only |
| Eval set of 50 **real** NIT/BOQ/corrigendum sets with gold labels, read with the live AI and OCR | Next: needs real tender files and an AI key. `backend/scripts/score_second_reader` and `score_clause_reader` measure the two AI readers |
| Ask: streamed answers with the page beside them, English, Hinglish and 11 Indian languages, voice input and read-aloud where the browser has them, BOQ rows included | Done |
| Eligibility: each condition by rule, path to eligible, what-if, pre-bid letter | Done |
| Bid pack: the tender's own forms filled, one PDF per cover, rejection checks, BOQ pricing | Done |
| Before `ENABLE_EXPERIMENTAL_AI` is ever turned on: the voice briefing assumes a turnover nobody entered | Open |

### Blind accuracy, first run on unseen tenders (December 2026)

Rules only, no live AI. "Left open" means the app asks the user to check.

| Part | Result |
|---|---|
| Bid file, 4 tenders | 52 of 76 papers found (68%); 64 of 76 (84%) with the lines it lists for the user |
| Bid file, 8 tenders, one version earlier | 106 of 158 papers found (67%), 112 of 130 made papers right (86%) |
| Eligibility, 100 ordinary clauses, independent reviewer | 49 right, 50 left open, 1 wrong. None wrongly passed |
| Eligibility, 50 trick clauses, same reviewer | 17 right, 31 left open, 2 wrong (both "not eligible" by mistake). None wrongly passed |
| Tender header facts, 30 | 26 right, 4 left open, 0 wrong |

Someone must still read the whole tender once before bidding.

## Frontend rework

| Item | Status |
|---|---|
| UX spec, design system, app shell, all pages rebuilt | Done |
| Old pages moved to `legacy/frontend/` (not built) | Done |
| Contact and legal details in `src/lib/site.js` (domain bidbharo.com); legal entity, address, phone, grievance officer, jurisdiction pending from you | Waiting on details |
| `robots.txt`, `sitemap.xml`, PWA manifest and icons, per-page canonical URL | Done |
| Frontend unit tests (Vitest: money and date helpers, tender state logic; `npm test`, 174 passing). Found and fixed a rounding bug: “4.85 L” was saved as ₹4,84,999.99 | Done |
| Browser smoke test of the main flow in CI | Next |

## Phase 2: win the works contractor

| Item | Status |
|---|---|
| Tender alerts page; new matches with their estimated verdict by email (all alerts after a purchase, the first one free) | Done (backend + screens; digest 07:30 IST, reminders 08:00 IST) |
| EMD and bank guarantee ledger (page, tender link, refund due when a tender is lost or dropped) | Done (backend + screens; digest 07:30 IST, reminders 08:00 IST) |
| Reminders: document expiry, guarantee expiry, refunds pending, tenders closing; bell in the top bar and a morning email | Done (backend + screens; digest 07:30 IST, reminders 08:00 IST) |
| Win/loss record: moving a tender to Won or Lost asks for your price, L1 and rank; the tender header shows the gap to L1, and Today shows win rate and average gap to L1 | Done |
| Hindi UI and Hindi tender summaries | Later |
| Teams: invites, roles, several companies in one login, Desk across companies | Done |
| EMD recovery letters: request, reminder, escalation | Done |
| Schedule of quantities printed inside the notice is read as the BOQ; an uploaded BOQ file always takes its place | Done |
| CI: lint, tests and build on every push (`.github/workflows/ci.yml`) | Done |
| WhatsApp alerts, replies (START, STOP, DUE, HELP) and campaigns | Built; needs a WhatsApp Business account and its secrets |

## Phase 3: data moat

Licensed tender mirror, award and L1 price intelligence, content library, programmatic SEO pages, pricing relaunch. Starts after the ITR written licence.
