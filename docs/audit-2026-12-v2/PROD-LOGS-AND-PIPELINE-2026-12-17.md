# Prod logs and AI pipeline audit, 2026-12-17

Evidence: Render logs 2026-12-16 06:55 to 2026-12-17 05:26 UTC (2,475 lines), Render service events and memory metrics, code read.
Not available: prod database (jobs and `credit_ledger_and_ai_runs` timings), per-request latency (not logged), LLM call timings (not logged).
Anything below marked "inferred" is not proven by a log line.

## What happened

1. **The API instance is killed for running out of memory.** Render events: `server_failed ... oomKilled memoryLimit 512Mi` at 2026-12-16 11:12:50 and 2026-12-17 05:20:28.
   Both came 10 to 20 seconds after a tender import started PDF ingestion. Memory metric today: 141 MB at boot, 322 MB at idle once the fastembed model is loaded, then killed above 512 MB when two documents were ingested at once (`JOB_WORKER_CONCURRENCY=2`).
2. **A kill drops every request in flight.** Render's proxy answers while the instance is down, with no CORS header. The browser reports that as the CORS error on `/api/auth/me`. The CORS config itself is correct (preflight returns the right `access-control-allow-origin` for `bidbharo.vercel.app`).
3. **The in-flight job then waits ten minutes.** `STALE_RUNNING_MINUTES = 10` in `jobs.py`: a job whose worker died is only re-queued when its lock is ten minutes old. The "Reading pages" step in the screenshot is that wait.
4. **The retry fails.** Uploads are on the container's local disk (`storage=local`), which a restart wipes. Yesterday's recovery at 11:23 failed with `FileNotFoundError: /app/uploads/...`, three attempts, then the read was marked errored. Today's job will end the same way (recovery is due about 05:30).
5. **The service also sleeps.** Free plan, idle gaps of 100, 67, 46, 413 and 577 minutes in the logs. A wake takes 30 to 60 seconds, and the first request in that window fails.

## Why users are signed out

- 5 responses of `401` in the day, all as the first requests after a deploy or a wake: 06:56:30 (2), 08:54:50 (3, within one second: `alerts/searches`, `instruments`, `discovery/feed`).
- The frontend clears the session on any `401` from a non-auth endpoint (`src/services/api.js`).
- The 401 body is not logged, so expired token versus revoked session cannot be told apart. Inferred: fixed 24-hour token life (`ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24`) with no refresh, and `token_version` changes.
- Network errors and 5xx do **not** sign the user out (`AuthContext.jsx`). The CORS failure above is not what signs them out.

## Why the AI pipeline feels slow

Measured today (05:20): ITR document download about 3 s each, then ingestion started and the instance died 10 s later. No ingestion run completed in the 30-hour window, so there is no real prod LLM timing. From the code:

- Header facts and the requirement list are two LLM calls made one after the other (`_extract_tender_facts`). They are independent.
- Scanned pages are read one page at a time, up to 30 pages (`_ocr_scanned_pages`), each a vision call.
- Fallback providers are tried in order with 120 s client timeouts and no memory of a provider that just failed, so every call pays for the dead provider first.
- Eligibility (stage 2) is rules in code, no LLM: it is fast and is not the slow part.
- Embedding runs in-process on the web instance (fastembed), which is what makes idle memory 322 MB.
- Local dev DB sample (not prod): `rag_query` p50 0.5 s, p95 23 s; qwen3.8-27b average 6.1 s per call.

## Ratings (10 = excellent)

| Area | Score | Why |
|---|---|---|
| Pipeline design (tiers, sieve, SHA cache, citations, refunds) | 8 | Sound, cheap, verifiable |
| Credit ledger and billing integrity | 8.5 | Idempotent, server-decided, reconciled daily |
| Job queue design | 7 | Durable, retried, refunds on failure; recovery is slow |
| Frontend resilience | 7 | Keeps the session on network errors; polls sensibly |
| LLM routing | 6 | Fallbacks exist; no breaker state, serial calls, long timeouts |
| Auth and sessions | 5 | Hard 24 h expiry, no refresh, reason of 401 not logged |
| Ingestion latency | 4 | Serial LLM and OCR calls, 10 min recovery |
| Observability | 4 | No request latency, no LLM timing, no 401 reason |
| Memory discipline | 3 | 322 MB idle on a 512 MB limit |
| Prod reliability today | 2 | Two OOM kills, 100% of those jobs lost |
| File durability | 2 | Uploads and ITR cache on a disk that is wiped on restart |

## Improvements, in order

P0 (stops the failures)
1. Object storage: set `STORAGE_BACKEND=r2` (already supported) so uploads and `itr-cache/` survive restarts. Until then, when a stored file is missing, re-fetch it from ITR instead of failing.
2. Memory: set `JOB_WORKER_CONCURRENCY=1` (one ingestion at a time), and move embeddings off the instance (`EMBEDDING_PROVIDER=gemini`, check the 384-dimension column first) or move to a 2 GB plan. Render Starter is still 512 MB, so Starter alone does not fix this.
3. Recovery: on startup, re-queue every job locked by a previous instance immediately, instead of waiting `STALE_RUNNING_MINUTES`.

P1 (speed)
4. Run the header and requirements calls together (`asyncio.gather`); OCR pages four at a time with a semaphore. Expected: LLM stage roughly halves, scanned PDFs several times faster.
5. Remember a failing provider for 60 s (breaker) and shorten timeouts to 30 s for extraction.
6. Stop sleeping: a paid instance removes the 30 to 60 s wake and most of the "CORS" errors.

P2 (sessions and visibility)
7. Sliding sessions: re-issue the token when it is under half its life; log the 401 reason (`expired`, `revoked`, `tenant`).
8. Log request time, LLM call time and per-stage time for each ingestion, so the next report has numbers.
9. Silence the `localhost:6379` Redis attempts when no Redis is configured (one warning per request today).
10. Still open from before: the Render free Postgres expires 2026-12-19 05:59 UTC.

## Status, 2026-12-17

Done and deployed: Postgres file storage (`stored_files`, migration 0008), one ingestion at a time, 90 s job recovery, browser retry with a "waking up" notice, header and requirements LLM calls together, OCR four pages at a time, a one-minute skip for a failing LLM provider (timeouts 120 s to 60 s), sliding sessions (7-day token, renewed past half life, 30-day absolute limit, `token_expired` / `token_invalid` / `session_revoked` reasons logged), request timing log (`http_request`), per-stage ingestion timing (`ingest_stage_ms`), memory log (`ingest_memory`), `/api/admin/ops`, auth rate limit that still works without Redis, user jobs ahead of scheduled ones, jittered retries.

Not done: ingestion checkpoint after text extraction, embeddings off the instance (Gemini key returned 403), the 20-NIT golden set (needs real documents and LLM calls), billing crash-kill tests, real step and time left in the UI, Render alert on `server_failed` (your account), paid Postgres (your decision, before 2026-12-19 05:59 UTC).

Also done later 2026-12-17: ingestion checkpoint (page text saved after extraction and OCR, a retry resumes and a finished document deletes it), embedding model released after 5 idle minutes (about 180 MB), billing crash tests (rollback, duplicate charge, racing refund), a golden-set harness (`backend/tests/golden/README.md`, needs real NIT PDFs and RUN_LIVE_TESTS=1), honest wait messages on the reading screen. Not possible from here: Render `server_failed` alert (your account), moving embeddings to the Gemini API (key returned 403).
