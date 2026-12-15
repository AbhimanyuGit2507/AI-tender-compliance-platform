# BidBharo

Pay-per-tender bidding assistant for Indian government contractors: read an NIT, check eligibility against company papers, make the bid file.

## Stack
- Frontend: React + Vite, react-router, TanStack Query (`src/`). UI kit in `src/ui/`, server state in `src/data/hooks.js`, API client in `src/services/api.js`.
- Backend: FastAPI + async SQLAlchemy on Postgres with pgvector (`backend/app/`). LLM calls go through `services/llm_router.py`.
- Payments: Razorpay. Hosting: Render (API), Vercel (web).

## Where the rules live
- Business rules (pricing, free allowances, refunds, paywall) and phase status: `docs/ROADMAP_STATUS.md`. Read it before touching billing, metering or paid stages.
- All credit charges, refunds and paywall checks: `backend/app/services/credits.py`. The server decides every charge.
- Citations: `backend/app/services/citations.py` verifies each quoted snippet against page text; only verified pages reach the UI.

## Schema changes
Add an Alembic revision in `backend/alembic/versions/` (production path) and the same idempotent statement to `DEV_SCHEMA_PATCHES` in `backend/app/core/schema_patches.py` (tests and dev build the schema with `create_all`, which never adds columns).

## Verify before finishing
Run all four; the backend suite needs the local Postgres from `backend/.env` and takes about 2 minutes.
```
backend/.venv/bin/pytest backend/tests/ -q
npm test
npm run lint
npm run build
```

## Git
Never run `git stash`, `git reset` or `git checkout`: the working tree carries large uncommitted and staged work. Inspect with `git status` / `git diff`; change files only with edits.
