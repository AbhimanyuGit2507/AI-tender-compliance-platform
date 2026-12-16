# View a live tender free, pay to download, pay to analyse

Approved by the owner's request of 2026-12-16 ("full freedom ... implement and deploy").

## Problem
"Read tender" on Find tenders charged credits (or used the daily free read) and started AI analysis at once.
A contractor could not read the listing or get the files without paying for analysis.

## Design
| Step | Price | Notes |
|---|---|---|
| Open `/find/{irn}`: title, description, facts, dates, free estimate, document list | Free | Sign-in required (data licence: show records only to our users) |
| Download documents (one, or all as zip) | 10 credits, once per tender | Charged only when a file is actually delivered. Re-downloads free |
| Analyse with AI (import + "read") | 15 credits; 5 if documents already downloaded (once); 0 with the daily free read | A read includes downloads once the analysis succeeds. A refunded read includes nothing |

- Tenants that never bought credits: the existing 3 lifetime live-feed tenders cover downloads and analysis together.
- Cost control: tender detail is cached in Postgres (`feed_tenders`, 12 h) and shared by all tenants; downloaded
  files are cached in storage, so analysis and re-downloads do not call the provider again.
- Security: IRN format checked before any upstream call; a document id must belong to the tender in the URL.

## Edge rules
- The portal often cannot release every file. An unpaid zip with missing files returns `partial_documents`
  and charges only after the user agrees.
- While a paid analysis runs, downloads answer `analysing` (no second charge, no files kept if it fails).
- Price decisions for one tenant are serialised with a row lock.
- Deleting an analysed tender keeps its files available.
- Downloads count against the tenant's daily provider allowance; files over 50 MB are refused before billing.

## Approaches considered
1. **Server proxies and caches files (chosen).** We control the charge, re-downloads cost nothing, provider links stay private.
2. Return the provider's signed link. Less code, but every re-download bills ₹0.50 and the link can be shared.
3. Create a workspace tender on download. Re-uses screens, but mixes unanalysed files into "My tenders".

## Non-goals
Public or SEO tender pages; bulk export; AI previews on the free page.
