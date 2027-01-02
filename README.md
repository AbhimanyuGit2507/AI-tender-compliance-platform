# BidBharo

Pay-per-tender bidding assistant for Indian government contractors. It reads a tender notice, checks every eligibility
clause against the company's own papers with the page it came from, and prepares the bid file.

## What it does

| Step | What the customer gets | Where in the code |
|---|---|---|
| Find | Live tenders, saved alerts by email and WhatsApp | `backend/app/api/discovery.py`, `services/alerts.py` |
| Read | Dates, fees, EMD, scope and clauses, each tied to a page; 11 Indian languages besides English | `services/ingestion.py`, `services/nit_facts.py`, `services/language_read.py` |
| Check | Eligible, not eligible or needs a look, clause by clause | `services/requirement_rules.py`, `services/verdict.py` |
| Prepare | Letters, annexures, BOQ and a final check in one ZIP | `services/bidpack/` |
| Follow | Deadlines, corrigenda, EMD and guarantees to get back | `services/reminders.py`, `api/instruments.py` |

Prices, free allowances, refunds and what each pack gives: [`docs/ROADMAP_STATUS.md`](docs/ROADMAP_STATUS.md).

## How it is built

- **Web:** React 19, Vite, react-router, TanStack Query in `src/`. Screens in `src/screens/`, UI kit in `src/ui/`,
  server state in `src/data/`, translations in `src/lib/messages/`.
- **API:** FastAPI and async SQLAlchemy in `backend/app/`. Long work runs as jobs kept in Postgres (`services/jobs.py`),
  so a restart loses nothing.
- **Data:** Postgres 16 with pgvector. Redis is optional (rate limits, live progress).
- **AI:** every call goes through `services/llm_router.py`; rules decide the verdict, and quoted text is checked against
  the page before it is shown (`services/citations.py`).
- **Outside services:** Razorpay, Brevo (email), WhatsApp Business, India Tenders Register (tender feed).

## Run it on your computer

Needs Node 22, Python 3.12 and Docker.

```bash
cp backend/.env.example backend/.env
```

```bash
./dev.sh
```

This starts Postgres, Redis, the API on http://localhost:8000 (docs at `/api/docs`) and the web app on
http://localhost:5173, with a demo company. `./dev.sh status` and `./dev.sh stop` do what they say; the demo sign-in is in
`backend/scripts/seed_demo.py` and exists only on your computer.

## Before you push

```bash
backend/.venv/bin/pytest backend/tests/ -q
```

```bash
npm test && npm run lint && npm run build
```

GitHub runs the same checks on every push. A change to the database needs an Alembic revision and the same statement in
`backend/app/core/schema_patches.py`.

## Release

`main` goes live by itself: Render builds the API from `backend/Dockerfile` and runs the migrations at start; the web app is
published to Vercel. Settings are listed in `render.yaml` and `vercel.json`. Health: `/api/health/ready`.

## Documents

- `docs/ROADMAP_STATUS.md`: business rules and what is done
- `docs/ux/UX_SPEC.md`: screens and wording
- `docs/archive/`: old plans and reports, kept for reference only

Proprietary software. All rights reserved.
