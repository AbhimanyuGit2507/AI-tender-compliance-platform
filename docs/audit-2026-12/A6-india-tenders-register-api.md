# India Tenders Register (ITR) API: research notes

Researched 2026-12-15. Sources: live site pages and the OpenAPI spec (unauthenticated GETs only, no signup).
Raw spec: `/tmp/claude-1000/s/225052054039/scratchpad/itr_openapi.json` (OpenAPI 3.1.0, `info.version` 1.2.0, ~100 KB).
Spec URLs (identical bytes): `https://indiatendersregister.com/openapi.json` and `https://indiatendersregister.com/api/v1/openapi.json`.
`/api/openapi.json`, `/docs`, `/redoc` are 404. Human docs: `https://indiatendersregister.com/api/docs`. Also: `/llms.txt`, `/auth.md`, `/api` (landing), `/pricing`, `/terms`, `/sources`, `/status`.

## 1. Base URL, auth, limits

- Base URL: `https://indiatendersregister.com/api/v1`
- Auth (spec `security`, any one of):
  - `Authorization: Bearer <key>` (scheme `bearer`; also accepts an OAuth access token)
  - `X-API-Key: <key>` (scheme `apiKey`, in header)
  - OAuth2 authorizationCode: authorize `https://indiatendersregister.com/oauth/authorize`, token/refresh `https://indiatendersregister.com/oauth/token`, scope `api` ("Use the API, billed to the wallet"). Discovery: `/.well-known/oauth-authorization-server`. Mainly for MCP clients.
  - No query-param key.
- Key issuance: self-serve signup (name + email, emailed code), "no approval, no card". Keys made/revoked on dashboard. Agents can sign a person up via `/auth.md` (`POST /agent/identity` then `/agent/identity/claim`). We did not sign up.
- Unauthenticated call (`GET /api/v1`) returns 401:
  `{"error":"api_key_required","message":"An API key is required (Authorization: Bearer <key>). ...","signup":"https://indiatendersregister.com/signup","auth_md":"https://indiatendersregister.com/auth.md","docs":"https://indiatendersregister.com/api/docs"}`
- Rate limit / quota: only a daily safety cap per key, "100,000 calls by default; 429 past it, resets at midnight IST". No per-second limit documented. Higher caps on request (enterprise).
- Pagination: page-number based (no cursor). Tender search 20/page, `page` max 500 (=> max 10,000 results per query). Award search 50/page, `page` max 200. Responses carry `total, page, per_page, has_more, next_page`. Stats use `limit` (max 200). Everything else returned whole.
- Ids: tender `irn` = `^T[0-9A-Fa-f]{12}$` (e.g. `T49E7B53D7638`), "stable across corrigenda and portals". Buyers `org_slug`, firms `winner_slug` (`^[a-z0-9-]+$`). Portal's own ID in `source.tender_id` (searchable via `q`, incl. GeM bid number).
- Timestamps ISO 8601 UTC; award dates `YYYY-MM-DD`; amounts in rupees (float).
- Responses never link to government portals (portal named in `source.name`); contact details in portal text are masked. Canonical page in `Link` header on `GET /tender/{irn}`.
- Request style: unknown query params are rejected with 400 `unknown_parameter` (lists allowed params). Keep param names exact.
- MCP server: `https://indiatendersregister.com/mcp` (Streamable HTTP, OAuth 2.1), 26 tools, same billing.

## 2. Endpoints (all under `/api/v1`)

Billing tag from spec `x-billing`: `call` = Rs 0.50 per HTTP 200; `free`; `document` = Rs 0.50 when link returned.

| Method | Path | Billing | opId |
|---|---|---|---|
| GET | /tenders/search | call | searchTenders |
| GET | /stats/tenders | call | tenderStats |
| GET | /tender/{irn} | call | getTender |
| GET | /tender/{irn}/history | call | getTenderHistory |
| GET | /tender/{irn}/documents | call | getTenderDocuments |
| POST | /documents/{id}/download | document | downloadDocument |
| GET | /documents/search | call | searchDocuments |
| GET | /tender/{irn}/ask | call | askTender |
| GET | /tender/{irn}/requirements | call | getRequirements |
| GET | /tender/{irn}/similar | call | similarTenders |
| GET | /orgs/search | call | searchOrgs |
| GET | /org/{slug} | call | getOrg |
| GET | /awards/search | call | searchAwards |
| GET | /stats/awards | call | awardStats |
| GET | /winners/search | call | searchWinners |
| GET | /winner/{slug} | call | getWinner |
| GET | /enums | free | listEnums |
| GET | /states | free | listStates |
| GET | /categories | free | listCategories |
| GET | /districts | free | listDistricts |
| GET | /buyer-groups | free | listBuyerGroups |
| GET | /sources | free | listSources |
| GET | /coverage | free | coverage |
| GET | /stats | free | stats |
| GET | /account | free | getAccount |
| POST | /account/topup | free | topUp |
| GET | /account/payments | free | listPayments |
| GET | /account/payments/{id} | free | getPayment |
| GET | /account/usage | free | getUsage |

No webhooks, no `changed_since`/`updated_after` filter, no bulk export on self-serve. Incremental sync = `published_after` / `published_within_days` + `sort=newest`, plus `/tender/{irn}/history` for corrigenda.

### GET /tenders/search (searchTenders)
"Live (or past) tenders by words and every filter. Word searches rank by relevance ...; otherwise soonest closing first. ... When a word search finds fewer than 10, close matches by meaning are added (snippet "Related by meaning", not counted in total). 20 a page."

Query params (all optional):
- `q` string: words in title, description, buyer, place, document text; or portal tender ID / reference / GeM bid number. Websearch syntax: `"exact phrase"`, `or`, `-not`.
- `state` enum slug: andaman-and-nicobar-islands, andhra-pradesh, arunachal-pradesh, assam, bihar, chandigarh, chhattisgarh, dadra-and-nagar-haveli-and-daman-and-diu, delhi, goa, gujarat, haryana, himachal-pradesh, jammu-and-kashmir, jharkhand, karnataka, kerala, ladakh, lakshadweep, madhya-pradesh, maharashtra, manipur, meghalaya, mizoram, nagaland, odisha, puducherry, punjab, rajasthan, sikkim, tamil-nadu, telangana, tripura, uttar-pradesh, uttarakhand, west-bengal
- `district` string: slug from /districts or a name (Pune, Gurgaon, Noida). Sets state when none given.
- `pincode` string `^\d{3}(\d{3})?$` (6 digits or 3-digit prefix)
- `category` enum: works, goods, services, consultancy
- `cat` string: supplier category slug (/categories); each tender has up to 3
- `sector` enum: construction, electrical-power, mechanical-hvac, it-telecom, health-medical, facility-services, transport-logistics, goods-supplies, consultancy-professional, agriculture-environment, mining-metals, oil-gas-chemicals, defence-security, disposal-auction
- `buyer_type` enum: central, state, psu, local, cooperative, private
- `dept` enum: pwd, cpwd, phed, irrigation, municipal, panchayat, development-authority, railway, metro, highways, electricity, oil-gas, mining, steel, defence, police, forest, health, universities, schools-education, banks, insurance, airports, ports-shipping, telecom-posts, agriculture, transport, courts-legislature
- `org` string: buyer org slug (includes child offices)
- `source` string: portal id (/sources), e.g. `ireps`
- `status` enum: active (default), expired, closed, awarded, cancelled, all
- `min_value`, `max_value` number >= 0 (estimated value, rupees)
- `min_emd`, `max_emd` number >= 0; `emd_exempt` bool
- `max_fee` number; `fee_free` bool
- `mse` bool; `mii` bool (Make in India)
- `type` enum: open, limited, global, eoi, auction, rate_contract, single
- `closing_within_days` int 0..365; `closing_after`, `closing_before` date (IST)
- `published_after`, `published_before` date; `published_within_days` int 0..365
- `match` enum: title, documents
- `listing` enum: closing-today, closing-this-week, tenders-below-10-lakh, tenders-10-lakh-to-1-crore, tenders-above-1-crore, tenders-above-10-crore, tenders-above-100-crore, emd-exempted-tenders, mse-tenders, make-in-india-tenders, global-tenders, expression-of-interest, gem-bids, e-auctions
- `sort` enum: relevance, closing, newest, value, value_asc (default relevance with q, else closing)
- `page` int 1..500, default 1

Response `TenderList`: `{total:int, page:int, per_page:int, has_more:bool, next_page:int|null, tenders:[TenderSummary]}`
`TenderSummary` (required: irn, title, status, url): `irn, title, buyer|null, org_slug|null, state|null, category|null, district|null, value_inr:number|null, emd_inr:number|null, published_at:datetime|null, closing_at:datetime|null, status, source:{id,name,tender_id}, snippet|null, url`

Real example (from docs, abridged): `GET /tenders/search?q=road&state=uttar-pradesh&category=works`
```json
{"total":50,"page":1,"per_page":20,"has_more":true,"next_page":2,
 "tenders":[{"irn":"TFBC02998D0BE","title":"Road Surface repairing work at connecting road between LC 24 to 26, ...",
  "buyer":"NORTH EASTERN RLY, IZZATNAGER DIVISION-ENGINEERING","org_slug":"izzatnager-division-engineering",
  "state":"uttar-pradesh","category":"works","district":null,"value_inr":29696906.03,"emd_inr":593900,
  "published_at":"2026-11-20T10:48:00.000Z","closing_at":"2026-12-14T09:30:00.000Z","status":"active",
  "source":{"id":"ireps","name":"Indian Railways e-Procurement (IREPS)","tender_id":"NER-IZN-2026-125|IZZATNAGER DIVISION-ENGINEERING/NORTH EASTERN RLY"},
  "snippet":null,"url":"https://indiatendersregister.com/tender/uttar-pradesh/road-surface-repairing-...-TFBC02998D0BE"}]}
```

### GET /stats/tenders
All search filters above (except page/sort) plus `group_by` enum: state (default), district, category, cat, sector, buyer_type, dept, org, source, status, month, week, value_band; `limit` 1..200 (default 50).
`TenderStats`: `{group_by, status, filters:object, total:{tenders, value_inr, with_value}, groups:[{key, name, tenders, value_inr, with_value}], note}`

### GET /tender/{irn}
`format` = `ocds` returns an OCDS 1.1 release instead.
`Tender`: `irn, source:{id,name,tender_id,read_at,first_seen}, ref_no, buyer:{chain:[string], org_slug, org_url}, title, description, category, product_category, tender_type, form_of_contract, covers:int, value_inr, emd_inr, fee_inr, dates:{published, document_download_start, document_download_end, prebid_meeting, bid_submission_start, bid_submission_end, bid_opening}, location:{text, district, state, pincode, district_slug}, status, flags:object, categories:[{slug,name,sector}], buyer_type, departments:[string], other_fields:object (raw portal fields), documents:[Document], corrigenda:[Corrigendum], bids:[{bidder, bidder_slug, stage, qualified:bool|null, amount_inr, rank}], awards:[{winner, winner_slug, winner_url, amount_inr, awarded_on:date, contract_no}], requirements_ready:bool, links:object, last_changed, url, note`
`Document`: `{id:int, name, kind, size_bytes, pages, text_status, has_text:bool, text_chars, price_inr}`
`Corrigendum`: `{no:int, title, description, published_at}`

### GET /tender/{irn}/history
`History`: `{irn, first_seen, last_changed, count, changes:[{at, cause, fields:object}], corrigenda:[Corrigendum], url}` (field old/new values inside `fields`).

### GET /tender/{irn}/documents
Params: `text` bool (adds text, no extra cost), `document_id` int, `offset` int>=0 (use `next_offset`), `max_chars` 1000..100000 (default 20000).
`Documents`: `{irn, count, price_inr, documents:[...], url}`

### POST /documents/{id}/download
200 `Download`: `{status:"ready"|"waiting", document_id, name, charged_inr, download_url (short-lived), expires_at, retry_after:int}`. 202 = still fetching from portal, retry after `retry_after` s, not charged. 410 `unavailable` = cannot deliver, not charged. Note: downloads are fetched from portal on demand.

### GET /documents/search
`q`* (3+ chars), `irn` (limit to one tender), `limit` 1..30 (default 10). Live tenders only.
`Passages`: `{q, count, passages:[{irn, tender, document_id, document, page, text, score, buyer, state, closing_at, value_inr, status, url}]}`

### GET /tender/{irn}/ask
`q`* (3+ chars). `Answer`: `{irn, question, answer, sources:[{n, document_id, document, page, text}], url, note}`. 503 `ai_unavailable` when AI down/daily limit.

### GET /tender/{irn}/requirements
`Requirements`: `{irn, requirements:{scope_summary, eligibility, min_turnover, similar_work_experience, technical_requirements, documents_required, emd_and_fees, performance_security, contract_period, payment_terms, mse_startup_relaxations, key_dates, pre_bid_meeting, site_location, contact_office, sources:[{n, document_id, document, page}], made_at}, url, note}` (all strings nullable). 404 `no_document_text` if no readable text. 503 possible.

### GET /tender/{irn}/similar
`status` enum active (default), all. `Similar`: `{irn, method:"meaning"|"category"|"none", count, tenders:[TenderSummary]}`

### GET /orgs/search
`q`* (3+), `limit` 1..50 (default 20). `OrgList`: `{q, count, orgs:[{name, slug, n_tenders, n_all, parent, url}]}`

### GET /org/{slug}
`Org`: `name, slug, kind, state, parents:[{name,slug}], children:[{name,slug,n_tenders,n_all}], live_tenders, tenders:[TenderSummary], recent_awards:[...], company:{cin,name,kind,indiacos_url}|null, tender_counts:{live, all_time, awarded, live_value_inr, first_published, last_published}, awards_summary:{contracts, value_inr, winners, first_award, last_award}, top_winners:[...], awards_by_year:[{year, contracts, value_inr}], top_categories:[...], note, url`

### GET /awards/search ("At least one filter")
`q`, `winner` (fuzzy, 3+), `winner_slug`, `org`, `awarded_after`/`awarded_before` date, `min_amount`/`max_amount`, `sort` enum newest|oldest|amount|amount_asc|relevance, `page` 1..200. 50/page.
`AwardList`: `{total, page, per_page, has_more, next_page, awards:[Award]}`; `Award`: `{winner, winner_slug, winner_url, amount_inr, awarded_on, contract_no, irn, title, buyer, org_slug, state, url}`

### GET /stats/awards
`group_by` enum winner (default), org, state, cat, category, buyer_type, dept, source, month, year; `limit` 1..200 (default 25). Docs examples also pass `cat`, `state` filters.
`AwardStats`: `{group_by, filters, total:{contracts, tenders, value_inr, winners}, groups:[{key, name, contracts, tenders, value_inr, share_of_value_pct, url}], note}`

### GET /winners/search, GET /winner/{slug}
`q`* (3+). `WinnerList`: `{q, count, winners:[{slug, name, contracts_won, value_won_inr, last_award, url}]}`.
`Winner`: totals `{contracts_won, value_won_inr, buyers, first_award, last_award, tenders_bid, ranked_l1, disqualified}`, `top_buyers, by_state, by_year, top_categories, recent_awards, company:{cin,...,match}|null, gst:{gstin,...,match}|null, awards_search, url` (CIN/GST is "a name match, not proof of identity").

### Free lists
`/enums` (every filter value), `/states` (`{count, states:[{slug,name,live_tenders,closing_7d,live_value_inr,url}]}`), `/categories` (`{sectors:[{slug,name,live_tenders,url,categories:[{slug,name,about,live_tenders,url}]}]}`), `/districts` (`{count, districts:[{state,slug,name,formerly,other_names,live_tenders,url}]}`), `/buyer-groups`, `/sources` (`{count, sources:[{id,name,platform,covers,status,live_on_register,all_time,live_on_portal,last_read}]}`), `/coverage`, `/stats` (`{live, all_time, closing_today, new_today, orgs, sources_live, live_value, docs_text, data_date_ist}`). Free but still need a key.

### Account (free)
`GET /account` -> `{account, balance_inr, price_per_call_inr, calls_remaining, top_up}`; `POST /account/topup` body `{"amount": 500|5000|50000}` -> 201 with `pay_url`, `status_url` (human pays on Razorpay); `GET /account/payments`, `/account/payments/{id}` (pending|paid|expired); `GET /account/usage?limit=1..500`.

### Errors
Shape: `{"error": "<code>", "message": "...", "docs": "https://indiatendersregister.com/api/docs"}` plus optional `states`, `allowed`, `balance_inr`, `top_up`, `packs_inr`, `signup`.

| HTTP | codes |
|---|---|
| 400 | unknown_parameter, query_too_short, filter_required, invalid_state, invalid_district, invalid_category, invalid_cat, invalid_sector, invalid_buyer_type, invalid_dept, invalid_type, invalid_sort, invalid_match, invalid_listing, invalid_date, invalid_number, invalid_pincode, invalid_group_by, invalid_irn |
| 401 | api_key_required (WWW-Authenticate points OAuth clients at metadata) |
| 402 | insufficient_balance (e.g. "Your wallet balance is ₹0.20; each call costs ₹0.50. ...") |
| 403 | account_suspended |
| 404 | not_found, no_document_text |
| 410 | unavailable (document) |
| 429 | quota_exceeded ("Daily limit of 100000 calls reached on this key ... resets at midnight IST.") |
| 503 | ai_unavailable, payments_unavailable |

All errors are free.

## 3. Data coverage

- Claims: "every public tender in India": central/state depts, PSUs, local bodies, GeM bids. Homepage (2026-12-15): 1,84,253 live tenders; 8.9 lakh on record; 12,634 new in 24 h; 14,435 closing today; 51,235 buyer orgs; "2,856 official sites read"; live value Rs 5.09 lakh crore.
- `/sources` page lists ~236 source rows: 210 "Read regularly", 25 "Being added", 1 "Planned". Includes: CPPP (eprocure, ~2,933 live), Central Govt e-Tenders (etenders.gov.in), CPPP e-Publishing, GeM bids (~45,466 live), IREPS (Railways), MSTC, Defence Procurement Portal (being added), state NIC/GePNIC portals (Maharashtra mahatenders, Tamil Nadu, Karnataka KPPP, HP, Arunachal, Meghalaya, ~32 e-procurement rows), PSUs (BHEL, Coal India, IOCL, NTPC, ONGC, BEML; BPCL being added), plus own-site tenders (AIIMS, CSIR, ICAR, IISc/IISERs, DAE, ESIC, DDA, ports, airports, discoms, universities).
- "GeM bid results and awards" sources show 0 live (awards are historic, not live).
- Update frequency: "Portals are read every night (busy ones) or every week (quiet ones)". Not real-time. Each record has `source.read_at`, `first_seen`. `/sources` gives `last_read` per portal.
- History/awards: `status` expired/closed/awarded/cancelled/all; `/awards/search`, `/stats/awards`, `bids` (bidder, stage, qualified, amount, rank, i.e. tech/fin opening results) and `awards` on tender, "where the portal publishes them". Depth of historical archive not stated; domain is ~2 weeks old, so pre-launch history depends on backfill.
- Documents: listed per tender with text (text layer + OCR), passage search, AI Q&A and requirements. File download via short-lived `download_url` (Rs 0.50; fetched from portal on demand, may 202/410). URLs never point to the government portal.
- Corrigenda: `corrigenda[]` on tender + `/history` field-level diffs ("every change since the tender was first read"). Changes before first read are not captured.
- OCDS 1.1 export per tender (`format=ocds`).

## 4. Pricing and licence

- Prepaid wallet, no subscription. Rs 50 free credit once (~100 calls). Rs 0.50 per successful (HTTP 200) call incl. empty searches and each page; document download = Rs 0.50. Errors and free endpoints cost nothing.
- Top-ups: Rs 500 (pay Rs 590), Rs 5,000 (Rs 5,900), Rs 50,000 (Rs 59,000), 18% GST added. ~1,000 / 10,000 / 1,00,000 calls. UPI/card/netbanking via Razorpay. GST invoice from Billion Insights Ventures Pvt. Ltd.
- No volume discount published. Enterprise: "Custom - Volumes and feeds to fit: bulk and scheduled deliveries, a portal or state read first, higher daily caps, dedicated support". Contact support@indiatendersregister.com (also accounts@indiatendersregister.com; phone +91 87004 99972). "There are no bulk downloads on the self-serve plan."
- Prices can change "with notice on this site"; existing credit is kept.
- Licence (`/terms#licence`, effective 29 Nov 2026), verbatim:
  - "API and MCP (with an account). You may use the data you receive for your own business, commercial use included, and show individual records to your own users and customers inside your product or service."
  - "Not allowed without a separate written licence from us: reselling, sublicensing or redistributing the data as data, or publishing it in whole or in substantial part; building a competing database; scraping or bulk extraction of the website beyond the API within its limits."
  - robots.txt: "Reselling the data or building a competing database needs a written licence".
- Answer for BidBharo: showing individual tender records to paying users inside the app is explicitly allowed. A full mirror/cache that powers a general tender search, export or alerts across all of India is likely "publishing in substantial part" or a "competing database" (BidBharo is itself a tender platform). Get a written licence before building ingestion. Best-practice clause: show source portal and read date, cite ITR `url`.
- Liability cap: fees paid in prior 3 months (or Rs 1,000). Service "as is". Can suspend for misuse. Indian law; courts at registered office (Noida, UP).

Cost model (self-serve, ex-GST): daily new-tender sync of ~12,600 tenders = ~632 search pages/day = Rs 316/day (~Rs 9,500/month) for summaries only. Fetching every new tender in full (`/tender/{irn}`) adds ~Rs 6,300/day (~Rs 1.9 lakh/month). Per-user on-demand search: Rs 0.50 per page view of results. Cache aggressively; use free `/enums`, `/states`, `/categories` for filters.

## 5. Credibility and risks

- Operator: Billion Insights Ventures Pvt. Ltd., B-104, Sector-6, Noida, Gautam Buddha Nagar, UP 201301. CIN U62090UP2026PTC241369 (incorporated 2026; NIC 62090 = IT services), GSTIN 09AAOCB3302M1ZH. Social: X @indiatendersreg, YouTube @indiatendersregister, LinkedIn.
- Domain `indiatendersregister.com` registered 2026-11-29 (RDAP; registrar Cloudflare). Terms effective the same day. Blog sitemap lastmod 2026-12-06..2026-12-14. The service is about 2.5 weeks old at research time.
- No independent reviews, press, or search-index presence found (web search for the name returned nothing relevant).
- Strengths: well-designed API, OpenAPI 3.1, OCDS, clear errors, clear licence, cheap entry, broad source list with per-portal freshness.
- Risks:
  - Brand-new single vendor: pricing, terms, survival unproven. Terms change unilaterally.
  - Data is scraped from government portals. Some portals (GePNIC/NIC CAPTCHA, GeM) restrict automated access in their own terms. Upstream breakage = gaps. Weekly reads for quiet portals.
  - Daily batch freshness (night/weekly) vs competitors' near-real-time.
  - Licence ambiguity for a competing tender product (see section 4).
  - AI fields (`/ask`, `/requirements`) can be wrong; disclaim to users.
  - Per-call pricing scales with traffic; must cache.

## 6. Alternatives (India tender data)

- Tender247, TenderTiger, BidAssist, TendersOnTime, TenderDetail: established commercial aggregators (BidAssist claims "5+ crore tenders from 80K+ sources"). No public self-serve API docs or price lists found; data feeds/APIs are sales-led (expect annual contracts; redistribution usually barred). Contact sales (BidAssist: contact@bidassist.com).
- CPPP (eprocure.gov.in): official central listing incl. CPPP e-publishing and a GeM bids slice (`/cppp/latestactivetendersnew/gemdata`). No official RSS or API found. HTML listings; tender detail pages are CAPTCHA-protected. AOC (award of contract) pages exist.
- data.gov.in (OGD): no current bid-level tender dataset found; mostly aggregate stats. Licence GODL-India allows reuse with attribution where data exists.
- GeM (gem.gov.in / bidplus): no public bids API found. Bid listing pages public; GeM terms restrict automated access. GeM publishes aggregate stats only.
- NIC GePNIC state portals (`*.eprocure.gov.in/nicgep`, ~30 states, plus etenders.gov.in): uniform software, so one scraper covers many. Active-tender lists public; detail and document pages behind CAPTCHA. Legality: public government data has no copyright bar on facts, but bypassing CAPTCHA may breach portal terms and IT Act s.43 (unauthorised access); keep polite rates, no CAPTCHA solving, attribute source. Moderate legal and high maintenance risk.
- Third-party scrapers (Apify actors: `ironlabs/gepnic-tenders`, `foxlabs/india-government-tenders`, `nexgendata/gem-tenders-india`, `jungle_synthesizer/india-eprocure-tender-scraper`; ~USD 1-9 per 1,000 rows): cheap, unofficial, no warranty, same legal exposure.
- World Bank procurement notices API: official, free, only WB-financed projects.

Recommendation: prototype with ITR (cheap, clean API) behind an adapter interface; email ITR for a written licence before ingesting at scale; keep a fallback adapter (own GePNIC/CPPP listing scraper or a commercial feed) so a vendor exit is not fatal.

## 7. Proposed Python client (httpx async)

```python
from __future__ import annotations
import asyncio
from datetime import date
from typing import Any, AsyncIterator, Literal
import httpx

BASE_URL = "https://indiatendersregister.com/api/v1"


class ITRError(Exception):
    def __init__(self, status: int, code: str, message: str, body: dict[str, Any]):
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code, self.body = status, code, body


class ITRClient:
    """Async client for India Tenders Register API v1. Every 200 on a `call` endpoint costs Rs 0.50."""

    def __init__(self, api_key: str, *, base_url: str = BASE_URL, timeout: float = 30.0):
        self._http = httpx.AsyncClient(
            base_url=base_url,
            headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
            timeout=timeout,
        )

    async def __aenter__(self) -> "ITRClient":
        return self

    async def __aexit__(self, *exc) -> None:
        await self._http.aclose()

    async def _req(self, method: str, path: str, *, params: dict | None = None, json: dict | None = None) -> dict:
        # API rejects unknown params; drop None and stringify bools/dates.
        clean = {k: (str(v).lower() if isinstance(v, bool) else v.isoformat() if isinstance(v, date) else v)
                 for k, v in (params or {}).items() if v is not None}
        r = await self._http.request(method, path, params=clean, json=json)
        body = r.json()
        if r.status_code >= 400:
            raise ITRError(r.status_code, body.get("error", "unknown"), body.get("message", ""), body)
        return body

    # --- Tenders (billed) ---
    async def search_tenders(
        self, *, q: str | None = None, state: str | None = None, district: str | None = None,
        pincode: str | None = None, category: Literal["works", "goods", "services", "consultancy"] | None = None,
        cat: str | None = None, sector: str | None = None, buyer_type: str | None = None, dept: str | None = None,
        org: str | None = None, source: str | None = None,
        status: Literal["active", "expired", "closed", "awarded", "cancelled", "all"] | None = None,
        min_value: float | None = None, max_value: float | None = None,
        min_emd: float | None = None, max_emd: float | None = None, emd_exempt: bool | None = None,
        max_fee: float | None = None, fee_free: bool | None = None, mse: bool | None = None, mii: bool | None = None,
        type: str | None = None, closing_within_days: int | None = None,
        closing_after: date | None = None, closing_before: date | None = None,
        published_after: date | None = None, published_before: date | None = None,
        published_within_days: int | None = None, match: Literal["title", "documents"] | None = None,
        listing: str | None = None,
        sort: Literal["relevance", "closing", "newest", "value", "value_asc"] | None = None, page: int = 1,
    ) -> dict:  # TenderList
        p = {k: v for k, v in locals().items() if k != "self"}
        return await self._req("GET", "/tenders/search", params=p)

    async def iter_tenders(self, max_pages: int = 500, **filters) -> AsyncIterator[dict]:
        page = 1
        while page and page <= max_pages:
            data = await self.search_tenders(page=page, **filters)
            for t in data["tenders"]:
                yield t
            page = data["next_page"] if data["has_more"] else None

    async def tender_stats(self, group_by: str = "state", limit: int | None = None, **filters) -> dict:
        return await self._req("GET", "/stats/tenders", params={"group_by": group_by, "limit": limit, **filters})

    async def get_tender(self, irn: str, *, ocds: bool = False) -> dict:
        return await self._req("GET", f"/tender/{irn}", params={"format": "ocds" if ocds else None})

    async def get_tender_history(self, irn: str) -> dict:
        return await self._req("GET", f"/tender/{irn}/history")

    async def get_tender_documents(self, irn: str, *, text: bool | None = None, document_id: int | None = None,
                                   offset: int | None = None, max_chars: int | None = None) -> dict:
        return await self._req("GET", f"/tender/{irn}/documents",
                               params={"text": text, "document_id": document_id, "offset": offset, "max_chars": max_chars})

    async def download_document(self, document_id: int, *, max_wait_s: float = 120) -> dict:
        """POST until status=ready. 202 (waiting) is free; 410 raises ITRError('unavailable')."""
        waited = 0.0
        while True:
            r = await self._http.post(f"/documents/{document_id}/download")
            body = r.json()
            if r.status_code == 200:
                return body  # Download: download_url, expires_at, charged_inr
            if r.status_code != 202:
                raise ITRError(r.status_code, body.get("error", "unknown"), body.get("message", ""), body)
            delay = float(body.get("retry_after", 5))
            waited += delay
            if waited > max_wait_s:
                raise TimeoutError(f"document {document_id} still waiting")
            await asyncio.sleep(delay)

    async def search_documents(self, q: str, *, irn: str | None = None, limit: int | None = None) -> dict:
        return await self._req("GET", "/documents/search", params={"q": q, "irn": irn, "limit": limit})

    async def ask_tender(self, irn: str, q: str) -> dict:
        return await self._req("GET", f"/tender/{irn}/ask", params={"q": q})

    async def get_requirements(self, irn: str) -> dict:
        return await self._req("GET", f"/tender/{irn}/requirements")

    async def similar_tenders(self, irn: str, *, status: Literal["active", "all"] | None = None) -> dict:
        return await self._req("GET", f"/tender/{irn}/similar", params={"status": status})

    # --- Buyers, awards, winners (billed) ---
    async def search_orgs(self, q: str, *, limit: int | None = None) -> dict:
        return await self._req("GET", "/orgs/search", params={"q": q, "limit": limit})

    async def get_org(self, slug: str) -> dict:
        return await self._req("GET", f"/org/{slug}")

    async def search_awards(self, *, q: str | None = None, winner: str | None = None, winner_slug: str | None = None,
                            org: str | None = None, awarded_after: date | None = None, awarded_before: date | None = None,
                            min_amount: float | None = None, max_amount: float | None = None,
                            sort: str | None = None, page: int = 1) -> dict:
        p = {k: v for k, v in locals().items() if k != "self"}
        return await self._req("GET", "/awards/search", params=p)

    async def award_stats(self, group_by: str = "winner", limit: int | None = None, **filters) -> dict:
        return await self._req("GET", "/stats/awards", params={"group_by": group_by, "limit": limit, **filters})

    async def search_winners(self, q: str) -> dict:
        return await self._req("GET", "/winners/search", params={"q": q})

    async def get_winner(self, slug: str) -> dict:
        return await self._req("GET", f"/winner/{slug}")

    # --- Free lists ---
    async def enums(self) -> dict: return await self._req("GET", "/enums")
    async def states(self) -> dict: return await self._req("GET", "/states")
    async def categories(self) -> dict: return await self._req("GET", "/categories")
    async def districts(self) -> dict: return await self._req("GET", "/districts")
    async def buyer_groups(self) -> dict: return await self._req("GET", "/buyer-groups")
    async def sources(self) -> dict: return await self._req("GET", "/sources")
    async def coverage(self) -> dict: return await self._req("GET", "/coverage")
    async def stats(self) -> dict: return await self._req("GET", "/stats")

    # --- Account (free) ---
    async def account(self) -> dict: return await self._req("GET", "/account")
    async def usage(self, limit: int | None = None) -> dict: return await self._req("GET", "/account/usage", params={"limit": limit})
    async def payments(self) -> dict: return await self._req("GET", "/account/payments")
    async def payment(self, payment_id: int) -> dict: return await self._req("GET", f"/account/payments/{payment_id}")
    async def topup(self, amount: Literal[500, 5000, 50000]) -> dict:
        return await self._req("POST", "/account/topup", json={"amount": amount})
```

Integration notes: store `irn` as the foreign key; dedupe on it. Treat 402 as "billing exhausted" alert, 429 as stop-until-midnight-IST, 503 as retry later. Never retry 4xx blindly. Daily sync: `iter_tenders(status="active", published_within_days=1, sort="newest")` then `get_tender_history` only for tenders a user saved.
