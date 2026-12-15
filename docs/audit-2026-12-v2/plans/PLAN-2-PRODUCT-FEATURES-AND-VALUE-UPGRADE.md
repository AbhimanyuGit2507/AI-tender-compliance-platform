# PLAN-2: Product Features and Value Upgrade (Implementation Plan)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Each paid stage delivers an artifact worth about 10× its price:
- corrigendum watch with impact
- BOQ findings
- a correct MSE/Startup/MII/JV engine
- clause-cited pre-bid queries
- a submission-ready Bid Pack v2
- a Go/No-Go brief
- consultant multi-company workspaces

**Architecture:**
- New logic goes into focused service modules under `backend/app/services/`: `corrigendum_watch.py`, `boq_parser.py`, `boq_rules.py`, `preferences.py`, `jv.py`, `prebid.py`, `bid_pack.py`, `brief.py`.
- Each module is deterministic first. The LLM is used only through `llm_router` stage keys from PLAN-1.
- Every quoted text passes `citations.verify`.
- Every charge goes through `backend/app/services/credits.py`.
- UI is built per PLAN-3, against endpoints defined here.

**Tech Stack:** FastAPI, async SQLAlchemy, Postgres 16 + pgvector, Alembic, PyMuPDF, openpyxl/xlrd, python-docx, pytest + pytest-asyncio; React + TanStack Query + Vitest.

**Spec:** `docs/audit-2026-12-v2/01-MARKET-AND-PRODUCT-AUDIT.md` (§3-§5). Shared contracts: `docs/audit-2026-12-v2/plans/MASTER-EXECUTION-ROADMAP.md`. Extraction agents: `PLAN-1-AI-PIPELINE-AND-MODEL-ROUTER.md`. UI: `PLAN-3-UI-UX-DESIGN-SYSTEM-AND-WORKBENCH.md`.

## Global Constraints

- **Verify gate.** Before any "done", run all four:
  - `backend/.venv/bin/pytest backend/tests/ -q`
  - `npm test`
  - `npm run lint`
  - `npm run build`

  The backend suite needs the local Postgres from `backend/.env` and takes about 2 minutes.
- **Git.** Never run `git stash`, `git reset` or `git checkout`. The tree carries large uncommitted work. Change files only with edits, and stage only the files you touched.
- **Schema changes.** Every change gets an Alembic revision in `backend/alembic/versions/` named `NNNN_desc.py`, with `revision` equal to the file stem. It must also add the same idempotent SQL (`IF NOT EXISTS`) to `DEV_SCHEMA_PATCHES` in `backend/app/core/schema_patches.py`. Revisions and their sprints:

  | Revision | Sprint |
  |---|---|
  | `0010_corrigendum_watch` (down `0009_extraction_runs`) | S3 |
  | `0011_boq_analysis` | S3 |
  | `0012_prebid_bidpack` | S4 |
  | `0013_company_profile_v2` | S4 |
  | `0016_team_workspaces` (down `0015_pricing_v2`) | S7 |

- **Charges.** Every charge, refund and paywall check goes through `backend/app/services/credits.py`. No new price constants. Stage costs come from runtime_config `pricing.stage_costs`, owned by PLAN-5.
- **Pricing rules.**
  - Pre-bid queries are part of `eligibility`.
  - BOQ findings are part of `read`.
  - Bid Pack v2 and the final check are part of `bid_file`.
  - A corrigendum re-analysis is a free re-run of `read` on a paid tender.
  - Paid results never appear before payment, except the `UNPAID_PREVIEW` brief (counts only, no verdicts).
- **Rules come from the NIT.**
  - Similar-work defaults are DoE 3×40/2×50/1×80, or CPWD 40/60/80 when the authority is CPWD. Use them only when the NIT is silent, and mark them `assumed=True`.
  - Updating is simple 7% per year from the completion date to bid opening, within a 7-year window.
  - MSE EMD/fee exemption is automatic for goods and services only. For works it is `depends_on_nit`.
  - MSE means micro and small, not medium. MSE gets no PBG exemption.
  - PPP-MII: Class-I is 50% local content or more, Class-II is 20% or more, purchase-preference margin is 20%, purchases under ₹5 L are exempt, and above ₹10 Cr an auditor or CA certificate is required.
- **LLM calls** use only these PLAN-1 stage keys: `corrigendum.diff`, `boq.review`, `extract.scope_boq`, `extract.qualification`, `extract.submission`, `bidpack.prebid`, `bidpack.narrative`, `bidpack.review`. Call `llm_router.complete(stage=..., tenant_id=..., tender_id=...)`, which logs to `llm_calls`.
- **Justification whitelist.** Every legal or justification citation must be in `backend/app/services/rule_whitelist.py`:
  - GFR 2017 rules 153, 161, 170, 171 and 173
  - Works Manual 2025 §3.9.1 and §5.1.1-5.1.3
  - Goods Manual 2024 ch.1 para 4-5
  - PPP-MII Order dated 19.07.2024
- **Copy.** Write "credits" in full, never "cr". Money is formatted with `formatINR` from `src/lib/format.js`.

## Review Focus

1. **Corrigendum moves the closing date earlier**, or the PDF says "extended" but the date is earlier. Expected: apply the new date, record history, show a `critical` severity alert, and re-run reminders against the new date. Test: `test_corrigendum_earlier_close_is_critical`, Task A4.
2. **GePNIC BoQ with 3 merged header rows, a protection row and a "Total carried over" row.** Expected: header found, subtotal excluded from the sum, `item_no` sorted naturally. Test: `test_gepnic_three_row_header_and_carried_over`, Task A6.
3. **"Medium" enterprise on a goods tender.** Expected: EMD exemption `no`, and the eligibility verdict and the final check agree. Test: `test_medium_msme_no_emd_exemption_consistent`, Task B2.
4. **Two concurrent `POST /api/compliance/{id}/check` calls where the first fails.** Expected: exactly one charge and one refund, and the second request returns 409 `stage_running`, never results. Test: `test_concurrent_eligibility_lock`, Task B0.
5. **Consultant user opens a tender of client company A while switched to client B.** Expected: 404, and no data from A leaks into B's vault or bid pack. Test: `test_client_company_isolation`, Task C2.

---

## Phase A: S3, corrigendum + BOQ (revisions 0010, 0011)

### Task A0: Delete the AI-theater features

**Files:**
- Delete: `backend/app/services/swarm_review.py`, `mock_committee.py`, `clause_graph.py`, `voice_briefing.py`, `visual_drawing_detector.py`, `monte_carlo_ptw.py`
- Modify: `backend/app/api/advanced_ai.py` (remove routes at `:69`, `:87`, `:117`, `:145`, `:176`; delete the file if no routes remain, and remove its `include_router` in `backend/app/main.py`)
- Modify: `backend/app/core/config.py` (remove `enable_experimental_ai`, `:64`); `render.yaml:34-35`
- Modify: `backend/tests/test_advanced_ai.py` (replace it with one test that the routes are gone)

**Interfaces:**
- Produces: nothing.
- Consumes: nothing.

- [ ] **Step 1: Write the failing test** `test_theater_routes_removed` in `backend/tests/test_advanced_ai.py`:
  ```python
  @pytest.mark.parametrize("path", ["swarm-review", "monte-carlo-ptw", "mock-committee"])
  async def test_theater_routes_removed(client, auth_headers, tender_id, path):
      r = await client.post(f"/api/advanced-ai/{tender_id}/{path}", headers=auth_headers)
      assert r.status_code == 404
  ```
  Reuse the existing client and auth fixtures in that file.
- [ ] **Step 2: Run it.** Command: `backend/.venv/bin/pytest backend/tests/test_advanced_ai.py -q`. Expected: FAIL with 410 != 404.
- [ ] **Step 3: Delete the files, routes and flag listed above.** Then run `grep -rn "swarm_review\|mock_committee\|clause_graph\|voice_briefing\|visual_drawing\|monte_carlo" backend/app src`. Expected: no hits.
- [ ] **Step 4: Run the full backend suite.** Expected: PASS.
- [ ] **Step 5: Commit.** `git add -A backend/app/services backend/app/api/advanced_ai.py backend/app/main.py backend/app/core/config.py render.yaml backend/tests/test_advanced_ai.py && git commit -m "chore: remove experimental AI theater services"`

### Task A1: Migration 0010_corrigendum_watch

**Files:**
- Create: `backend/alembic/versions/0010_corrigendum_watch.py`
- Modify: `backend/app/core/schema_patches.py` (DEV_SCHEMA_PATCHES)
- Modify: `backend/app/models/models.py` (Tender, CorrigendumChange, TenderRequirement, new TenderFieldHistory)
- Test: `backend/tests/test_migrations.py`

**Interfaces:** Produces these columns and tables:
- `tenders.source_irn text NULL` (indexed)
- `tenders.source_last_changed timestamptz NULL`
- `tenders.watch_enabled bool NOT NULL DEFAULT true`
- `corrigendum_changes` gains:
  - `field_name text NULL`
  - `old_value jsonb`, `new_value jsonb`
  - `old_page int`, `new_page int`
  - `old_quote text`, `new_quote text`
  - `severity text CHECK (severity IN ('critical','high','info'))`
  - `verified bool NOT NULL DEFAULT false`
  - `applied_at timestamptz NULL`
- `tender_requirements.supersedes_id uuid NULL REFERENCES tender_requirements(id)`
- `tender_field_history(id uuid pk, tenant_id uuid, tender_id uuid fk cascade, field_name text, old_value jsonb, new_value jsonb, source_document_id uuid NULL, page int NULL, quote text NULL, changed_by text CHECK IN ('corrigendum','user','import'), created_at timestamptz default now())`, indexed on `(tender_id, created_at)`
- Backfill: `UPDATE tenders SET source_irn = summary_jsonb->>'itr_irn' WHERE source_irn IS NULL AND summary_jsonb ? 'itr_irn'`

- [ ] **Step 1: Write the failing test** `test_0010_columns_exist`. It runs `alembic upgrade head` on the test DB as the existing tests in `test_migrations.py` do, then:
  ```python
  cols = await column_names("tender_field_history")
  assert {"field_name","old_value","new_value","quote","changed_by"} <= cols
  assert "supersedes_id" in await column_names("tender_requirements")
  assert "source_irn" in await column_names("tenders")
  ```
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_migrations.py -q`. Expected: FAIL.
- [ ] **Step 3: Write the revision** (`down_revision = "0009_extraction_runs"`), with matching `downgrade`. Add the same statements to `DEV_SCHEMA_PATCHES`. Add the ORM models.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(db): 0010 corrigendum watch schema"`

### Task A2: Content-based corrigendum detection on upload

**Files:**
- Modify: `backend/app/services/document_classifier.py` (expose `is_corrigendum_text(first_pages: list[str]) -> CorrigendumSignal`)
- Modify: `backend/app/api/tenders.py:118-129` (filename routing becomes a hint only)
- Modify: `backend/app/services/ingestion.py` (classification step `:314-367` sets `TenderDocument.is_corrigendum`)
- Test: `backend/tests/test_document_classifier.py`

**Interfaces:**
- Produces: `@dataclass CorrigendumSignal(is_corrigendum: bool, number: str | None, refers_to_ref: str | None, evidence: str)`.

- [ ] **Step 1: Write the failing tests:**
  - `test_corrigendum_detected_by_content_not_filename`: text "CORRIGENDUM-1 to NIT No. 12/EE/CD-III/2026-27 … date extended up to 19.01.2027", filename `Corri-1.pdf`. Assert `is_corrigendum is True`, `number == "1"`, `refers_to_ref == "12/EE/CD-III/2026-27"`.
  - `test_hindi_shuddhipatra_detected`: "शुद्धिपत्र संख्या 2". Assert True.
  - `test_nit_mentioning_corrigendum_clause_not_flagged`: an NIT page with "corrigendum, if any, will be published on the website". Assert False.
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_document_classifier.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Scoring rules:
  - Title-zone match (first 600 chars) of `corrigendum|addendum|amendment no|शुद्धिपत्र` gives +3.
  - "extended up to / revised / in place of / read as" gives +1 each.
  - A reference to an NIT number gives +2.
  - A score of 4 or more means corrigendum.
  - A non-tender corrigendum doc must not set the tender to `invalid_document` (`ingestion.py:316-342`).
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(corrigendum): detect corrigenda by content"`

### Task A3: Field-level diff with grounded quotes

**Files:**
- Modify: `backend/app/services/corrigendum_detector.py` (rewrite `detect_corrigendum_changes`)
- Create: `backend/app/services/money_parse.py` (shared with PLAN-1 value checks; if PLAN-1 already created it, reuse it)
- Test: `backend/tests/test_corrigendum_diff.py`

**Interfaces:**
- Consumes:
  - `citations.verify(snippet, page_index) -> VerifyResult` (`backend/app/services/citations.py:66-85`)
  - `llm_router.complete(stage="corrigendum.diff", ...)`
- Produces:
  - `async def detect_corrigendum_changes(db, tender_id: UUID, corrigendum_doc_id: UUID) -> list[CorrigendumChangeDTO]`
  - `CorrigendumChangeDTO(field_name: str|None, requirement_id: UUID|None, old_quote: str|None, new_quote: str, old_value, new_value, old_page: int|None, new_page: int, verified: bool)`
  - `money_parse.parse_inr(text: str) -> Decimal | None`: handles "Rs. 2,50,000/-", "₹1.35 Crore" and "48.5 lakh"
  - `money_parse.parse_date_in(text: str) -> date | None`: handles "19.01.2027" and "19/01/2027"

  `field_name` is one of `closing_at`, `opening_at`, `prebid_at`, `emd_inr`, `tender_fee_inr`, `estimated_value_inr`, `completion_period_days`, `bid_validity_days`, `requirement`, `boq_item`, `document_list`.

- [ ] **Step 1: Write the failing tests:**
  - `test_date_extension_verified`: stub the LLM to return `new_quote="last date … extended up to 19.01.2027"`, where that text is on page 1 of the corrigendum. Assert `field_name=="closing_at"`, `new_value=="2027-01-19"`, `verified is True`.
  - `test_fabricated_date_rejected`: the LLM returns "15.02.2027" while the corrigendum says "15.01.2027". Assert `verified is False`, and the change is not auto-applied.
  - `test_parse_inr_variants`: `parse_inr("Rs. 2,50,000/-")==250000`; `parse_inr("₹1.35 Crore")==13500000`; `parse_inr("48.5 lakh")==4850000`.
  - `test_waits_for_parent_nit`: when the NIT job is still queued, the corrigendum job's `run_after` is later than the NIT job's (assert on the `jobs` rows).
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_corrigendum_diff.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `verified = verify(new_quote).status in {"verified","relocated"}` AND the parsed value occurs in `new_quote`.
  - When `old_quote` is given, it must also verify against the parent NIT pages.
  - Delete the 60% bag-of-words rule (`corrigendum_detector.py:32-37`).
  - Enqueue with `run_after = parent_job.run_after + 5s`. If the parent job is not yet `done`, the handler raises `RetryLater`.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(corrigendum): grounded field-level diff"`

### Task A4: Apply changes, write history, compute impact

**Files:**
- Modify: `backend/app/api/corrigendum.py:52-107`
- Create: `backend/app/services/corrigendum_impact.py` (replaces the unused `procurement_math.calculate_corrigendum_impact`, `:589-645`, which you delete)
- Test: `backend/tests/test_corrigendum_apply.py`

**Interfaces:**
- Produces:
  - `async def auto_apply(db, tender_id) -> list[TenderFieldHistory]`: applies only verified date and money fields.
  - `async def apply_requirement_change(db, change_id) -> TenderRequirement`: inserts the replacement row with `supersedes_id`.
  - `async def compute_impact(db, tenant_id, tender_id) -> ImpactReport(severity: Literal["critical","high","info"], verdict_before: str|None, verdict_after: str|None, items: list[ImpactItem])`.
- Endpoint: `POST /api/corrigendum/{tender_id}/apply` with body `{"change_ids": [uuid]}`. Returns `{"applied": n, "impact": ImpactReport}`. Re-running eligibility is free through `credits.charge` (idempotent).

- [ ] **Step 1: Write the failing tests:**
  - `test_apply_inserts_replacement_requirement`: after apply, the old row has `is_superseded` True, a new row has `supersedes_id == old.id`, and its `numeric_value` equals the new value.
  - `test_auto_apply_updates_closing_at_with_history`: `tender.closing_at` is the new date, and one `tender_field_history` row has `changed_by=="corrigendum"` and the quote set.
  - `test_corrigendum_earlier_close_is_critical`: a new close earlier than the old one gives `severity=="critical"`.
  - `test_verdict_flip_is_critical`: a relaxed turnover threshold flips NOT_ELIGIBLE to ELIGIBLE, so the severity is critical and both `verdict_before` and `verdict_after` are set.
  - `test_reapply_is_idempotent`: applying the same change twice gives one history row.
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_corrigendum_apply.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement the severity rules exactly:**
  - **critical:** the verdict flips, or `closing_at` moves earlier, or EMD rises by more than 20%.
  - **high:** a new or changed requirement, or a BOQ quantity change above 10% on any of the top-20 items by amount.
  - **info:** anything else.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(corrigendum): apply with replacement, history and impact"`

### Task A5: ITR watch job and notifications

**Files:**
- Create: `backend/app/services/corrigendum_watch.py`
- Modify: `backend/app/services/scheduler.py` (daily `corri-watch:YYYY-MM-DD` at 06:30 IST); `backend/app/services/jobs.py` (register handler); `backend/app/services/tender_feed.py` (add `get_tender(irn) -> dict` if absent)
- Test: `backend/tests/test_corrigendum_watch.py`

**Interfaces:**
- Produces:
  - `async def run_corrigendum_watch(db, *, max_calls: int) -> WatchStats(checked:int, changed:int, docs_fetched:int)`
  - A notification row `kind="corrigendum"`, `dedupe_key=f"corri:{tender_id}:{doc_sha}"`, link `/tenders/{id}/changes`
  - A job enqueue `ingest_document` for each new corrigendum document. The email goes out through PLAN-4 flow `alert_corrigendum`, which subscribes to that notification kind.
- Config: runtime_config `corrigendum_watch.max_calls_per_day` (default 2000), flag `flags.corrigendum_watch`.

- [ ] **Step 1: Write the failing tests** (stub `tender_feed.get_tender`):
  - `test_watch_skips_unchanged_last_changed`: same `last_changed`, so `changed==0` and no notification.
  - `test_watch_fetches_new_corrigendum_and_notifies`: a new `corrigenda[]` entry gives 1 ingest job and 1 notification with kind `corrigendum`.
  - `test_watch_respects_max_calls`: 5 tenders with `max_calls=3` gives `checked==3`.
  - `test_watch_only_open_tenders`: tenders past `closing_at`, or in a `won/lost/dropped` stage, are skipped.
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_corrigendum_watch.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Select `tenders WHERE source_irn IS NOT NULL AND watch_enabled AND closing_at > now() AND bid_stage IN ('new','reviewing','preparing')`, ordered by `closing_at`, then apply the limit.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(corrigendum): daily ITR watch with alerts"`

### Task A6: Migration 0011 and BOQ parser v2 (Excel)

**Files:**
- Create: `backend/alembic/versions/0011_boq_analysis.py`. It adds to `boq_items`:
  - `sheet text`, `row_ref text`, `section text`
  - `is_subtotal bool default false`
  - `rate_status text`, `estimated_rate numeric(14,2)`
  - `page int NULL`, `source text CHECK IN ('xlsx','xls','pdf')`

  It also creates `boq_findings(id uuid pk, tenant_id, tender_id fk cascade, boq_item_id uuid NULL fk, rule text, severity text CHECK IN ('high','medium','info'), message text, evidence jsonb, created_at)`. Add the same to DEV_SCHEMA_PATCHES.
- Create: `backend/app/services/boq_parser.py`
- Modify: `backend/app/services/ingestion.py:548-602` (call `boq_parser.parse_workbook`); `backend/app/api/boq.py:39-50` (exclude subtotals, natural sort)
- Test: `backend/tests/test_boq_parser.py`. Fixtures go in `backend/tests/fixtures/boq/`: `gepnic_3row_header.xlsx`, `cppp_qty_before_unit.xls`, `formula_no_cache.xlsx`. Generate them with openpyxl in a `conftest` helper; do not commit real tender files without a licence.

**Interfaces:**
- Produces:
  - `def parse_workbook(path: Path) -> list[BOQRow]`
  - `BOQRow(sheet:str, row_ref:str, item_no:str|None, description:str, unit:str|None, qty:Decimal|None, rate:Decimal|None, amount:Decimal|None, is_subtotal:bool, section:str|None, warnings:list[str])`
  - `def natural_key(item_no: str) -> tuple`

- [ ] **Step 1: Write the failing tests:**
  - `test_gepnic_three_row_header_and_carried_over`: the header is found at row 4. Rows "Total carried over" and "Sub-Total" have `is_subtotal=True`. `sum(amount for non-subtotal) == printed grand total`.
  - `test_column_order_by_header_text`: in the qty-before-unit file, `rows[0].qty == Decimal("125.50")` and `rows[0].unit == "cum"`.
  - `test_formula_without_cache_flagged`: `"formula_no_cached_value" in rows[k].warnings`, and the row is kept.
  - `test_natural_sort`: `sorted(["10","2","1.10","1.9"], key=natural_key) == ["1.9","1.10","2","10"]`.
  - `test_api_boq_total_excludes_subtotals`: `GET /api/boq/{id}` total equals the item sum.
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_boq_parser.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - Header detection: scan the first 30 rows. A header row matches at least 3 of `{sl|s.no|item, description, unit, qty|quantity, rate, amount}`, case-insensitive. Merge up to 3 stacked header rows.
  - Subtotal detection: description matches `/total|sub-total|carried over|b\/f|c\/f/i` with an empty qty, OR the amount equals the sum of the preceding non-subtotal rows since the last subtotal (±1).
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(boq): header-aware GePNIC/CPPP parser and 0011 schema"`

### Task A7: BOQ from SoQ pages in the PDF

**Files:**
- Modify: `backend/app/services/boq_parser.py` (add `rows_from_page_tables(page_irs, section_pages) -> list[BOQRow]`)
- Modify: `backend/app/services/ingestion.py` (use the `PageIR.tables` that `find_tables` already computes, `:487-492`; pages come from the PLAN-1 section map, kind `boq`)
- Test: `backend/tests/test_boq_parser.py`

**Interfaces:**
- Consumes: PLAN-1 `DocumentSection(kind="boq", page_start, page_end)` from `document_sections`.
- Produces: `BOQRow` with `source="pdf"`, `page` set, and `row_ref=f"p{page}:r{n}"`.
- Fallback: if fewer than 3 rows come from tables, call `extract.scope_boq` (PLAN-1). Keep only rows whose description verifies on the page.

- [ ] **Step 1: Write the failing tests:**
  - `test_soq_table_rows_extracted`: a synthetic PyMuPDF page with a 6-column table gives 4 rows, each with `page==3`.
  - `test_llm_fallback_rows_must_verify`: a stubbed LLM returns 2 rows, one of them fabricated. Only 1 row is kept.
- [ ] **Step 2: Run the tests.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(boq): extract SoQ tables from PDF pages"`

### Task A8: BOQ abnormality rules and export

**Files:**
- Create: `backend/app/services/boq_rules.py`
- Create: `backend/app/data/unit_lexicon.json` (about 120 entries: description regex, then the allowed units)
- Modify: `backend/app/api/boq.py` (`GET /api/boq/{tender_id}` adds `findings`; the `/export` XLSX gains a `Findings` sheet)
- Test: `backend/tests/test_boq_rules.py`

**Interfaces:**
- Produces:
  - `def run_rules(rows: list[BOQRow], spec_text_index: PageIndex | None) -> list[Finding]`
  - `Finding(rule: Literal["unit_mismatch","missing_spec","item_not_in_boq","qty_outlier","amount_mismatch","total_mismatch","lump_sum","duplicate"], severity, message, row_ref, evidence: dict)`
- `boq.review` (LLM) is used only for `missing_spec` / `item_not_in_boq` matching, when the full-text search matches nothing.

- [ ] **Step 1: Write the failing tests:**
  - `test_unit_mismatch_rcc_in_kg`: "Providing and laying RCC M25" with unit "kg" gives `unit_mismatch` with severity high.
  - `test_amount_mismatch`: qty 10 × rate 100 ≠ amount 1200 gives `amount_mismatch` high.
  - `test_total_mismatch`: the printed total differs from the item sum by more than 1 → high.
  - `test_qty_outlier_share`: one non-LS item over 25% of the total amount gives `qty_outlier` medium.
  - `test_lump_sum_counted`: "LS" units give `lump_sum` info, with `evidence["total"]` set.
  - `test_duplicate_items`: the same description and unit with different qty gives `duplicate` medium.
  - `test_no_findings_on_clean_boq`: returns `[]`.
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_boq_rules.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Persist the findings to `boq_findings` inside the read ingestion (no extra charge).
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(boq): abnormality rules and findings export"`

---

## Phase B: S4, decision and submission (revisions 0012, 0013)

### Task B0: Stage lock, not-ready guard, paid stages on the job queue

**Files:**
- Modify: `backend/app/services/credits.py` (add `stage_lock`)
- Modify: `backend/app/api/compliance.py:640-667`, `backend/app/api/generation.py:42-238`
- Modify: `backend/app/services/jobs.py` (handlers `run_eligibility`, `compile_bid_pack` with `on_failure` refund)
- Modify: `backend/app/api/plans.py:273-338` (delete legacy `/plans/consume`, if PLAN-5 S0 hasn't already)
- Test: `backend/tests/test_paywall_and_caps.py`

**Interfaces:**
- Produces:
  - `async def stage_lock(db, tender_id: UUID, stage: str) -> AsyncContextManager[None]`. Uses `pg_try_advisory_xact_lock(hashtext(tender_id||stage))`; if the lock is taken, it raises `HTTPException(409, {"code":"stage_running","stage":stage})`.
  - `POST /api/compliance/{id}/check` and `POST /api/generation/{id}/compile` both return `202 {"job_id": uuid}`. Progress streams on the SSE `GET /api/tenders/{id}/events` (PLAN-1/PLAN-3).
  - Charging a tender that is not ready raises `409 {"code":"tender_not_ready"}`. Ready means `status != 'ready'` is false and at least one non-superseded requirement exists. No charge is made.

- [ ] **Step 1: Write the failing tests:**
  - `test_concurrent_eligibility_lock`: two concurrent check calls give one 202 and one 409 `stage_running`. Exactly one `debit:` ledger row.
  - `test_eligibility_refused_on_unready_tender`: `status="processing"` gives 409 `tender_not_ready`, and the balance is unchanged.
  - `test_eligibility_job_failure_refunds`: make the handler raise, run the job to final failure, and assert a `refund:` row exists and the balance is restored.
  - `test_legacy_consume_removed`: `POST /api/plans/consume` returns 404.
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_paywall_and_caps.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Charge inside the same transaction that enqueues the job. The job `on_failure` calls `credits.refund(ledger_id)`.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "fix(credits): stage lock, not-ready guard, paid stages on job queue"`

### Task B1: Migration 0013 and company profile v2

**Files:**
- Create: `backend/alembic/versions/0013_company_profile_v2.py`. It creates `company_profiles` with:
  - `tenant_id uuid pk fk` (in S7, `company_id` replaces it as key; see C1)
  - `msme_category text CHECK IN ('micro','small','medium','none')`
  - `udyam_no text`, `udyam_valid_until date`
  - `social_category text CHECK IN ('sc_st','women','none') DEFAULT 'none'`
  - `dpiit_startup_no text`, `dpiit_valid_until date`
  - `states_of_interest text[] DEFAULT '{}'`
  - `contractor_enlistments jsonb DEFAULT '[]'`
  - `mii_local_content jsonb DEFAULT '[]'` (`[{product_line, pct}]`)
  - `updated_at`

  It also creates `jv_partners(id uuid pk, tenant_id, name text, pan text, share_pct numeric(5,2) CHECK (share_pct>0 AND share_pct<=100), turnover_by_fy jsonb, works jsonb, created_at)`, and adds `company_projects.completion_month date NULL`, `company_projects.nature_tags text[] DEFAULT '{}'` and `company_projects.jv_share_pct numeric(5,2) NULL`.

  Check the actual projects table name in `backend/app/models/models.py` before writing; projects may be stored as `company_facts` rows. If so, put these columns on a new `company_projects` table and backfill from facts with `fact_category='projects'`.

  Backfill `msme_category` from the existing `company_facts` (`fact_key in ('udyam','msme')`). The category is unknown at that point, so backfill `'small'`, flagged with `needs_confirm=true` in an `extra jsonb` column.
- Modify: `backend/app/core/schema_patches.py`, `backend/app/models/models.py`, `backend/app/api/company.py` (`GET/PUT /api/company/profile-v2`)
- Test: `backend/tests/test_company_vault.py`

**Interfaces:**
- Produces: `GET /api/company/profile-v2` returns `CompanyProfileV2 {msme_category, udyam_no, udyam_valid_until, dpiit_startup_no, dpiit_valid_until, states_of_interest: [str], contractor_enlistments: [{authority, class, category, valid_until}], mii_local_content: [{product_line, pct}], jv_partners: [...], needs_confirm: [field]}`. `PUT` validates:
  - Udyam number format `UDYAM-XX-00-0000000`
  - `pct` between 0 and 100
  - state names against the canonical list `backend/app/data/states.json` (36 states and UTs plus "Central / CPPP"; reuse it in `src/screens/Find.jsx`)

- [ ] **Step 1: Write the failing tests:**
  - `test_profile_v2_roundtrip`
  - `test_udyam_format_rejected`: 422
  - `test_backfill_marks_needs_confirm`
  - `test_states_validated_against_canonical_list`: "Ladakh" is accepted, "Narnia" gives 422
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_company_vault.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(company): structured profile v2 (MSE, DPIIT, enlistments, MII, JV)"`

### Task B2: Preference engine R1-R8, one MSE rule everywhere

**Files:**
- Create: `backend/app/services/preferences.py`, `backend/app/services/rule_whitelist.py`
- Modify: `backend/app/services/procurement_math.py` (delete `check_msme_exemption` `:264-300` and the MSE branch of `check_bank_guarantee_and_emd` `:475-485`)
- Modify: `backend/app/api/compliance.py:479-486`, `backend/app/services/bid_compiler.py:668-675` (remove hardcoded `is_msme=True` and `tender.category`)
- Test: `backend/tests/test_preferences.py`

**Interfaces:**
- Produces:
  - `def evaluate(tender: TenderFacts, profile: CompanyProfileV2, nit_clauses: list[RequirementRef]) -> list[PreferenceResult]`
  - `PreferenceResult(rule: Literal["R1_emd","R2_fee","R3_pbg","R4_price_match","R5_startup","R6_mii_class","R7_mii_preference","R8_validity"], applies: Literal["yes","no","depends_on_nit"], basis: str, nit_requirement_id: UUID|None, effect: str, numbers: dict)`
  - `TenderFacts(procurement_type: Literal["works","goods","services"], estimated_value_inr: Decimal|None, closing_at: datetime, divisible: bool|None, mii_class_restriction: Literal["class1_only","class1_class2",None])`
  - `basis` must be a key in `rule_whitelist.RULES`.

- [ ] **Step 1: Write the failing tests** (values from 01 §4.3):
  - `test_micro_goods_emd_exempt`: R1 is yes, basis `GFR_170_i`.
  - `test_small_works_emd_depends_on_nit`: R1 is `depends_on_nit`, with the NIT EMD clause id attached.
  - `test_medium_msme_no_emd_exemption_consistent`: R1 is no, AND the final check (`bid_compiler.run_two_layer_audit`) shows no MSE-exemption finding contradicting it. Both read `preferences.evaluate`.
  - `test_pbg_never_exempt_for_mse`: R3 is no.
  - `test_price_match_band`: L1 = 1,00,000 gives `numbers=={"band_low":100000,"band_high":115000,"max_share_pct":25}`.
  - `test_mii_class_thresholds`: 55 gives class1, 35 gives class2, 15 gives non_local. A `class1_only` restriction with class2 gives R6 `no`.
  - `test_mii_exempt_below_5_lakh`: value 4,99,999 means R6 effect "exempt".
  - `test_mii_auditor_cert_above_10_cr`: `numbers["certificate"] == "statutory_auditor_or_practising_CA_CMA"`.
  - `test_startup_relaxation_requires_valid_dpiit`: `dpiit_valid_until` before the closing date makes R5 `no`.
  - `test_basis_always_whitelisted`: every result's `basis in RULES`.
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_preferences.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Compliance rows of the EMD/fee kind take their status from `PreferenceResult`: `EXEMPTION_AVAILABLE` only when `applies=="yes"`.
- [ ] **Step 4: Run the tests and `test_procurement_math.py`.** Delete obsolete MSE tests there. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(rules): single MSE/Startup/MII preference engine"`

### Task B3: Similar-work and JV math driven by the NIT

**Files:**
- Modify: `backend/app/services/procurement_math.py:65-149` (similar work), `:154-191` (bid capacity); delete `check_joint_venture_qualification` `:332-429`
- Create: `backend/app/services/jv.py`
- Modify: `backend/app/api/compliance.py:385-503` (route by `requirement.category` and structured fields from PLAN-1 `extract.qualification`; delete title-substring routing incl. `"pan" in title_lower` `:494`)
- Test: `backend/tests/test_procurement_math.py`, `backend/tests/test_jv.py`

**Interfaces:**
- Consumes these PLAN-1 `extract.qualification` fields on `tender_requirements.structured jsonb`:
  - `{kind: "similar_work", options: [{count, pct}], window_years, nature, update_rate_pct, update_basis: "simple"|"compound"|null}`
  - `{kind:"jv", jv_allowed, max_members, lead_min_share_pct, member_min_share_pct, assessment: {criterion: "aggregate"|"lead_only"|"each_member_pro_rata"|"any_member"}, lead_must_meet_pct}`
  - `{kind:"bid_capacity", m: Decimal|None, n_years: Decimal|None}`
- Produces:
  - `def similar_work(projects, estimated_cost_inr, rule: SimilarWorkRule, bid_opening: date) -> SimilarWorkResult(passes:bool, best_option:str, matched:list, assumed:bool)`
  - `SimilarWorkRule.default_for(authority: str) -> SimilarWorkRule` (CPWD gives 40/60/80, else DoE 40/50/80; `assumed=True`)
  - `def bid_capacity(a_best_of_5y_updated, m, n, b) -> Decimal`
  - `def evaluate_jv(jv_rule, partners: list[JVPartner], criteria: dict[str, Decimal]) -> JVResult(per_member: list, aggregate_pass: bool, shortfalls: list[str], needs_prebid: bool)`

- [ ] **Step 1: Write the failing tests:**
  - `test_similar_work_simple_7pct_window`: a 2010 ₹3 Cr work on a 2027 bid lies outside the 7-year window, so it is excluded and `passes is False`. (Today it passes at 10% compound; see 01 §3.1.)
  - `test_similar_work_simple_interest`: a ₹5 Cr work completed 3 years before opening updates to `5 × (1 + 0.07×3) = 6.05` Cr.
  - `test_similar_work_uses_nit_threshold`: NIT options `[{count:2,pct:60}]` with two works at 55% fails, even though the DoE default 2×50 would pass.
  - `test_default_rule_marked_assumed`: no NIT rule and authority "CPWD" give options 40/60/80 with `assumed=True`.
  - `test_company_registration_not_routed_to_pan`: requirement title "Company registration with CPWD Class I" gives category `registration`, status not COMPLIANT on GST/PAN alone.
  - `test_jv_silence_creates_prebid`: `jv_allowed=True` with no assessment gives `needs_prebid=True` and status `UNVERIFIED`.
  - `test_jv_lead_must_meet_50pct`: a lead turnover shortfall gives a `shortfalls` entry naming the lead.
  - `test_no_hardcoded_jv_thresholds`: `grep`-style assertion that `jv.py` has no numeric literal 50/25/40 outside tests (use `inspect.getsource`).
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_procurement_math.py backend/tests/test_jv.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** For bid capacity: A = the best of the last 5 FY, each updated 7% simple to the current year. M from the NIT, else 1.5 (`assumed`). N from the completion period in years.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "fix(eligibility): NIT-driven similar work, bid capacity and JV math"`

### Task B4: Migration 0012 and pre-bid query generator

**Files:**
- Create: `backend/alembic/versions/0012_prebid_bidpack.py`. It creates:
  - `prebid_queries(id uuid pk, tenant_id, tender_id fk cascade, sl_no int, document text, clause_ref text, page int, existing_provision text, query text, requested_modification text NULL, justification text NULL, justification_rule text NULL, source text CHECK IN ('eligibility_gap','conflict','boq_finding','jv_silence','user_added'), requirement_id uuid NULL, created_at, updated_at)`
  - `bid_pack_items(id uuid pk, tenant_id, tender_id fk cascade, item text, nit_form_ref text, cover smallint CHECK IN (1,2,3), format_page_start int, format_page_end int, signer text, stamp_paper_value_inr numeric(10,2) NULL, notarised bool default false, source text CHECK IN ('vault','generated','user_upload'), status text CHECK IN ('ready','needs_fill','missing','expired'), fields_to_fill int default 0, generated_document_id uuid NULL, created_at, updated_at)`

  Add the same to DEV_SCHEMA_PATCHES.
- Create: `backend/app/services/prebid.py`
- Modify: `backend/app/api/compliance.py:670-716`. The route becomes `GET /api/compliance/{id}/pre-bid-queries?format=json|csv|docx`, plus `PUT /api/compliance/{id}/pre-bid-queries/{qid}` (edit) and `POST` (add `user_added`). All are guarded by `require_stage("eligibility")`. Generation runs inside the eligibility job (no extra charge).
- Test: `backend/tests/test_prebid.py`

**Interfaces:**
- Consumes: compliance results, `verify.critic` conflicts (PLAN-1), `boq_findings`, `JVResult.needs_prebid`, PLAN-1 `document_sections` (clause numbers).
- Produces:
  - `async def generate_prebid(db, tenant_id, tender_id) -> list[PrebidQuery]`
  - `def render_docx(queries, letterhead) -> bytes`
  - `def render_csv(queries) -> str` (columns exactly: `Sl No,Document,Clause,Page,Existing Provision,Query,Requested Modification,Justification`)

- [ ] **Step 1: Write the failing tests:**
  - `test_prebid_rows_use_verified_quotes`: every `existing_provision` verifies on `page`.
  - `test_prebid_clause_from_section_map_not_llm`: the LLM returns `clause_ref="Clause 99"`, but the section map says "ITB 4.2", so the stored value is `"ITB 4.2"`.
  - `test_justification_whitelist_enforced`: the LLM cites "Supreme Court 2019 judgment", so `justification_rule is None` and the justification text is dropped.
  - `test_no_generic_template_text`: no row contains "broader competitive participation".
  - `test_csv_header_exact`.
  - `test_docx_has_letterhead_and_table`: python-docx opens it; table rows equal the query count plus 1.
  - `test_prebid_locked_before_eligibility`: 402 `stage_locked`.
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_prebid.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** The `bidpack.prebid` LLM gets only `{existing_provision, gap, profile_numbers}` and must return `{query, requested_modification, justification_rule_key|null}`.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(prebid): clause-cited pre-bid query generator with DOCX/CSV"`

### Task B5: Bid Pack v2 (checklist, NIT-format forms, cover split, leak scanner, final check, ZIP)

**Files:**
- Create: `backend/app/services/bid_pack.py`, `backend/app/services/leak_scanner.py`
- Modify: `backend/app/services/bid_compiler.py` (keep the DOCX helpers; methodology/QC prompts move to `bidpack.narrative` and run only when `bid_pack_items` contains a methodology item); `backend/app/api/generation.py` (`GET /api/generation/{id}/pack.zip`; `GET /api/generation/{id}/final-check` returns the persisted result)
- Test: `backend/tests/test_bid_pack.py`, `backend/tests/test_bid_compiler.py`

**Interfaces:**
- Consumes: PLAN-1 `extract.submission` output, `SubmissionItem(item, nit_form_ref, cover, format_pages, signer, stamp_paper_value_inr, notarised)`, from `extracted_fields` (0009); `preferences.evaluate`; `similar_work`; `bid_capacity`; vault documents and expiry.
- Produces:
  - `async def build_checklist(db, tenant_id, tender_id) -> list[BidPackItem]`
  - `async def render_forms(db, tenant_id, tender_id) -> list[GeneratedDoc]`. Unfilled fields are rendered as `[[FILL: <name>]]`.
  - `def scan_cover1(text: str) -> list[LeakHit]`. Allow-list patterns: experience value, turnover, stamp paper `₹\s?\d+/-`, EMD amount, tender fee. Flags: `%\s*(below|above|less)`, "our rate", "quoted (amount|rate)", "total bid", and the BOQ grand total value.
  - `async def final_check(db, tenant_id, tender_id) -> FinalCheck(items: list[{check, status: "pass"|"fail"|"warn", evidence_page: int|None, fix: str}], submission_ready: bool)`, persisted on `generated_documents` (kind `final_check`).
  - `async def build_zip(...) -> bytes` with folders `Cover-1/`, `Cover-2/` and `00_Checklist.pdf`. Names follow `NN_<form-ref>_<short-name>.docx`.

- [ ] **Step 1: Write the failing tests:**
  - `test_experience_table_not_leak`: "₹ 12.50 Cr" in the experience table gives 0 hits. (Today it is flagged; verified in r-ai.md.)
  - `test_stamp_paper_not_leak`: "Stamp Paper of ₹100/-" gives 0 hits.
  - `test_discount_in_cover1_is_leak`: "we offer 4.5% below estimated cost" gives 1 hit.
  - `test_boq_total_in_cover1_is_leak`: the BOQ grand total string gives 1 hit.
  - `test_checklist_maps_nit_forms`: given the submission extraction with "Annexure-IV Affidavit (₹100 stamp paper, notarised)", the item has `cover==1`, `stamp_paper_value_inr==100` and `notarised is True`.
  - `test_fields_to_fill_counted`: a form with 3 unknown fields gives `fields_to_fill==3` and `status=="needs_fill"`.
  - `test_corrigenda_acknowledged_by_number`: 2 applied corrigenda appear in the undertaking text as "Corrigendum No. 1 dated …" and "No. 2 …"; the final check `corrigenda_acknowledged` passes.
  - `test_bg_validity_check`: BG valid until bid validity + 30 days gives fail with fix "Extend BG to bid validity + 45 days".
  - `test_final_check_persisted`: GET after POST returns the same items.
  - `test_zip_structure`: the namelist contains `Cover-1/`, `Cover-2/`, `00_Checklist.pdf`.
  - `test_no_forced_code_citations`: a methodology for a building work contains no "IRC:" or "MoRTH" unless those strings occur in the NIT text.
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_bid_pack.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** `bidpack.review` returns strict JSON (Pydantic `FinalCheckLLM`) used only for semantic checks: methodology vs scope, and signatory consistency. The deterministic checks above always run.
- [ ] **Step 4: Run the tests plus `test_bid_compiler.py`.** Update its assertions for the new leak scanner. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(bidpack): NIT-mapped submission pack v2 with cover split and final check"`

### Task B6: Go/No-Go brief endpoint

**Files:**
- Create: `backend/app/services/brief.py`, `backend/app/schemas/brief.py`
- Modify: `backend/app/api/tenders.py` (add `GET /api/tenders/{tender_id}/brief`)
- Test: `backend/tests/test_brief.py`

**Interfaces:**
- Produces this exact response schema. It is the shared contract with PLAN-3 Task B1; do not rename any field.
  ```python
  class Citation(BaseModel):
      page: int | None; clause_ref: str | None; snippet: str | None
      citation_status: Literal["verified","relocated","unverified"] | None
      assumed: bool = False
  class StageState(BaseModel):
      read: Literal["paid","locked","free_today"]; eligibility: Literal["paid","locked"]; bid_file: Literal["paid","locked"]
  class Verdict(BaseModel):
      key: Literal["ELIGIBLE","LIKELY_ELIGIBLE","NOT_ELIGIBLE","NEEDS_REVIEW"]; score: int; checked_at: datetime
  class EmdExemption(BaseModel):
      status: Literal["granted","denied","not_stated","not_applicable"]; citation: Citation | None
  class RulesFound(BaseModel):
      total: int; by_category: dict[str, int]
  class Blocker(BaseModel):
      title: str; detail: str; citation: Citation | None; fix_link: str | None
  class Risk(BaseModel):
      title: str; citation: Citation | None
  class CorrigendumDelta(BaseModel):
      field: str; was: str | None; now: str | None; citation: Citation | None
  class NextAction(BaseModel):
      key: Literal["read","eligibility","fix_blockers","bid_file","submit"]; label: str; cost_credits: int
  class Readiness(BaseModel):
      profile_pct: int; missing: list[str]        # e.g. ["turnover","works","msme_category"]
  class TenderBrief(BaseModel):
      tender_id: UUID
      stage_state: StageState
      verdict: Verdict | None                     # None until eligibility is paid (server-enforced)
      closing_at: datetime | None; prebid_meeting_at: datetime | None; prebid_query_deadline: datetime | None
      value_inr: int | None; bid_capacity_inr: int | None; headroom_inr: int | None
      emd_inr: int | None; emd_exemption: EmdExemption
      tender_fee_inr: int | None; performance_security_pct: float | None
      rules_found: RulesFound                     # always present, even before eligibility is paid
      blockers: list[Blocker]                     # [] until eligibility is paid; max 3
      risks: list[Risk]
      corrigenda: list[CorrigendumDelta]          # from tender_field_history (Task A4)
      next_action: NextAction
      readiness: Readiness                        # = profile_readiness(db, tenant_id)
  ```
  The JSON shape equals PLAN-3 Task B1 exactly. Mapping rules:
  - `verdict.key` keeps the existing compliance verdict vocabulary.
  - `emd_exemption.status` comes from `preferences.evaluate` R1:
    - `yes` → `granted`
    - `no` → `denied`
    - `depends_on_nit` with no NIT clause → `not_stated`
    - no EMD in the NIT → `not_applicable`
  - When `verdict.key == "NOT_ELIGIBLE"`, `next_action.key` is `fix_blockers`, never `bid_file` (fixes `src/data/tender.js:72-74`).
  - `cost_credits` reads runtime_config `pricing.stage_costs`. It is 0 for an already-paid stage, and 0 for read when the read is `free_today`.
- Also produces `async def profile_readiness(db, tenant_id: UUID, company_id: UUID | None = None) -> Readiness`.
  - Weights: turnover 3 FY 30, largest/similar work 25, MSE status 10, GST+PAN 10, enlistment 15, solvency 10.
  - `missing` keys come from `{"turnover","works","msme_category","gst_pan","enlistment","solvency"}`.
  - PLAN-4 uses it for the `setup_d2`/`setup_d5` flows and the Brevo attribute `profile_readiness_pct`.
  - Task B7 uses it for the readiness gate.

- [ ] **Step 1: Write the failing tests:**
  - `test_brief_unpaid_has_counts_no_verdict`: `verdict is None`, `blockers==[]`, `rules_found.total > 0`.
  - `test_brief_not_eligible_never_suggests_bid_file`: `next_action.key=="fix_blockers"`.
  - `test_brief_blockers_capped_at_three_with_citations`
  - `test_brief_emd_granted_only_when_preference_yes`: a works tender with no NIT clause gives `status=="not_stated"`.
  - `test_brief_json_matches_plan3_contract`: `set(resp.json()) == {"tender_id","stage_state","verdict","closing_at","prebid_meeting_at","prebid_query_deadline","value_inr","bid_capacity_inr","headroom_inr","emd_inr","emd_exemption","tender_fee_inr","performance_security_pct","rules_found","blockers","risks","corrigenda","next_action","readiness"}`.
  - `test_profile_readiness_weights`: turnover and works only gives `profile_pct==55`, and `missing` contains `msme_category`.
  - `test_brief_cost_from_runtime_config`: changing `pricing.stage_costs.eligibility` to 30 makes `next_action_cost_credits==30`.
  - `test_brief_other_tenant_404`
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_brief.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Read-only; compose from existing tables; no LLM.
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(brief): Go/No-Go brief endpoint"`

### Task B7: Profile-readiness gate before the first eligibility

**Files:**
- Modify: `backend/app/api/compliance.py` (check endpoint), `backend/app/services/brief.py` (`profile_readiness`)
- Modify: `src/screens/tender/Paywall.jsx`, `src/data/hooks.js` (consume `brief.readiness.missing`; inline form per PLAN-3)
- Test: `backend/tests/test_paywall_and_caps.py`; `src/lib/eligibility.test.js`

**Interfaces:**
- `POST /api/compliance/{id}/check` returns `409 {"code":"profile_incomplete","missing":[...]}` (subset of `profile_readiness().missing` among `turnover`, `works`, `msme_category`) **before charging** when this is the tenant's first eligibility ever and any of the 3 items is missing. The body flag `{"acknowledge_incomplete": true}` overrides it.
- Frontend: `export function readinessGaps(brief) -> string[]` in `src/lib/eligibility.js`.

- [ ] **Step 1: Write the failing tests:**
  - backend `test_first_eligibility_requires_minimum_profile`: 409 with no ledger row.
  - backend `test_acknowledge_incomplete_overrides`: 202, charged.
  - backend `test_second_eligibility_not_gated`.
  - Vitest `readinessGaps returns labels in fixed order`: `expect(readinessGaps({readiness:{profile_pct:40,missing:["msme_category","turnover"]}})).toEqual(["3-year turnover","MSE status"])`.
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_paywall_and_caps.py -q && npm test`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(eligibility): minimum-profile gate before first paid check"`

### Task B8: Free-question counter (first 20 per paid tender)

**Files:**
- Modify: `backend/app/services/credits.py` (question charging)
- Modify: `backend/app/api/rag.py:56-86` (use it; return `free_left`)
- Test: `backend/tests/test_credits_metering.py`

**Interfaces:**
- Produces `async def charge_question(db, tenant_id, tender_id, request_id: str) -> QuestionCharge(ledger_id: UUID|None, cost: int, free_left: int)`.
  - Questions are free while `count(ledger rows op='rag_query' AND cost=0 for this tender) < runtime_config pricing.question_free_per_tender` (default 20) AND `read` is paid for the tender. After that, `pricing.stage_costs.question` credits are charged.
  - A free question still writes a ledger row with `credits_delta=0` and `idempotency_key=f"q:{tenant}:{tender}:{request_id}"`. The unique key stops a double-submit from being charged twice (fixes the "no idempotency key on question" race).
  - A failure refunds, which for a free row means deleting it so the free slot returns.
- `free_left` is returned in the `POST /api/rag/{id}/query` JSON and in the streaming Ask `done` event (PLAN-3/PLAN-1 SSE contract: `{"event":"done","free_left":n,...}`).

- [ ] **Step 1: Write the failing tests:**
  - `test_first_20_questions_free`: 20 calls leave the balance unchanged and the last `free_left==0`. The 21st call debits 1.
  - `test_question_idempotent_on_request_id`: the same `request_id` twice gives 1 ledger row.
  - `test_question_requires_paid_read`: an unpaid tender gives 402 `stage_locked`.
  - `test_failed_free_question_returns_slot`: an LLM failure leaves `free_left` unchanged.
  - `test_free_allowance_from_runtime_config`: setting the config to 5 means the 6th question is charged.
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_credits_metering.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** Use the same savepoint and atomic-update pattern as `charge()` (`credits.py:128-191`). The frontend sends `request_id` (uuid v4 per submit).
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(credits): first 20 questions per paid tender free, idempotent"`

---

## Phase C: S7, teams and consultants (revision 0016)

### Task C1: Migration 0016_team_workspaces

**Files:**
- Create: `backend/alembic/versions/0016_team_workspaces.py` (`down_revision="0015_pricing_v2"`). It creates:
  - `memberships(user_id uuid fk users, tenant_id uuid fk tenants, role text CHECK IN ('owner','admin','bidder','viewer'), monthly_credit_limit int NULL, created_at, PRIMARY KEY(user_id, tenant_id))`
  - `client_companies(id uuid pk, tenant_id fk, name text, gstin text NULL, created_at, archived_at NULL)`

  It adds `company_id uuid NULL` to `tenders`, `company_facts`, `company_documents`, `company_profiles`, `jv_partners`, `instruments`, `saved_searches` and letterhead storage. Backfill: one default `client_companies` row per tenant (name = `tenants.name`), set every `company_id`, then `SET NOT NULL`. Backfill memberships from `users.tenant_id` with role `owner`. Add the same to DEV_SCHEMA_PATCHES.
- Modify: `backend/app/models/models.py`, `backend/app/core/security.py` (current-user resolution includes `company_id` from the `X-Company-Id` header, validated against the tenant)
- Test: `backend/tests/test_tenant_isolation.py`, `backend/tests/test_migrations.py`

**Interfaces:**
- Produces: `CurrentUser.company_id: UUID`, and `require_role(*roles)` that reads the membership from the DB (not the JWT; the existing `require_role`, `security.py:156-165`, trusts the JWT and is unused, so replace it).

- [ ] **Step 1: Write the failing tests:**
  - `test_0016_backfill_default_company`
  - `test_company_header_must_belong_to_tenant`: a foreign `X-Company-Id` gives 403
- [ ] **Step 2: Run them.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(teams): memberships and client companies schema"`

### Task C2: Scope every query by company, then invites, roles and spend limits

**Files:**
- Modify: every router that reads tenant-scoped company data: `backend/app/api/company.py`, `tenders.py`, `compliance.py`, `generation.py`, `rag.py`, `boq.py`, `corrigendum.py`, `instruments.py`, `alerts.py`
- Create: `backend/app/api/team.py`: `GET /api/team`, `POST /api/team/invite {email, role}` (email via PLAN-4 transactional `team_invite`), `PATCH /api/team/{user_id} {role, monthly_credit_limit}`, `DELETE /api/team/{user_id}`, `GET/POST /api/companies`, `PATCH /api/companies/{id}`
- Modify: `backend/app/services/credits.py` (`charge` enforces `viewer` cannot spend and the `bidder` monthly limit, returning `403 {"code":"role_cannot_spend"}` or `402 {"code":"member_limit_reached"}`)
- Test: `backend/tests/test_tenant_isolation.py`, `backend/tests/test_team.py`

**Interfaces:**
- Produces the endpoints above. Every ledger row gets `actor_user_id`; add it to `0016` if PLAN-5 `0005` did not.

- [ ] **Step 1: Write the failing tests:**
  - `test_client_company_isolation`: a tender of company A requested with company B's header gives 404, and B's bid pack contains no A vault docs.
  - `test_viewer_cannot_spend`: 403 `role_cannot_spend`, no ledger row.
  - `test_bidder_monthly_limit`: limit 50, spent 40, so an eligibility charge (25) gives 402 `member_limit_reached`.
  - `test_invite_creates_membership_on_accept`.
  - `test_ledger_records_actor`.
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_team.py backend/tests/test_tenant_isolation.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run them.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(teams): company-scoped data, invites, roles, spend limits"`

### Task C3: Bulk triage across clients and the company switcher

**Files:**
- Create: `POST /api/tenders/{id}/triage-clients` in `backend/app/api/tenders.py`, body `{company_ids: [uuid]}`. It copies the tender per company, reusing the cross-tenant SHA cache so no re-read is charged inside the same tenant. Then it charges `eligibility` per company through `credits.charge` and enqueues one eligibility job each. Returns `{results: [{company_id, job_id}]}`.
- Frontend (UI spec in PLAN-3 Phase C): `src/app/CompanySwitcher.jsx`; `src/data/hooks.js` (`useCompanies`, all keys include `companyId`); `src/services/api.js` (send `X-Company-Id`)
- Test: `backend/tests/test_team.py`; `src/data/hooks.test.js`

**Interfaces:**
- Produces: a query-key convention `qk.*(companyId, ...)`. Switching company clears company-scoped caches.

- [ ] **Step 1: Write the failing tests:**
  - backend `test_triage_charges_eligibility_per_company`: 3 companies give 3 `debit:` rows of 25.
  - backend `test_triage_insufficient_credits_atomic`: a balance of 60 for 3 companies (75) gives 402 and **no** partial charges.
  - Vitest `switching company invalidates company-scoped queries`.
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_team.py -q && npm test`. Expected: FAIL.
- [ ] **Step 3: Implement.** Pre-check the total cost against the balance inside one transaction.
- [ ] **Step 4: Run both.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(consultant): bulk client triage and company switcher"`

### Task C4: Free discovery shortlist (`bid_stage='shortlisted'`)

**Files:**
- Modify: `backend/app/api/discovery.py` (add `POST /api/discovery/{irn}/shortlist`)
- Modify: `backend/app/models/models.py` (allow `bid_stage` value `shortlisted`; if a CHECK constraint exists, update it in `0016_team_workspaces` and DEV_SCHEMA_PATCHES)
- Modify: `backend/app/services/reminders.py` (include `shortlisted` in closing reminders)
- Test: `backend/tests/test_discovery.py`

**Interfaces:**
- `POST /api/discovery/{irn}/shortlist` returns `201 {"tender_id": uuid, "bid_stage": "shortlisted"}`.
  - It creates a tender from ITR listing metadata only: title, authority, ref, closing_at, value, emd, `source_irn`, `summary_jsonb.itr_irn`.
  - No document is downloaded, no extraction runs and **no charge** is made.
  - It is idempotent per `(tenant, irn)`: a repeat call returns 200 with the same `tender_id`.
- "Read tender" on a shortlisted tender uses the existing import path (`discovery.py:283-340`) on the same `tender_id` and charges `read` as today. PLAN-3 Phase C renders the Shortlisted column and the Find "Shortlist" action.
- The corrigendum watch (Task A5) includes shortlisted tenders, so a date change alerts the user before they pay.

- [ ] **Step 1: Write the failing tests:**
  - `test_shortlist_is_free_and_idempotent`: two calls give the same id, no ledger rows, and `bid_stage=="shortlisted"`.
  - `test_read_after_shortlist_reuses_tender`: the import keeps the `tender_id` and charges 15 (or uses the daily free read).
  - `test_shortlisted_included_in_watch_and_reminders`.
- [ ] **Step 2: Run** `backend/.venv/bin/pytest backend/tests/test_discovery.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the tests.** Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(discovery): free shortlist without reading"`

---

## Phase exit gates

| Phase | Gate (in addition to the 4-command verify gate) |
|---|---|
| A (S3) | On the PLAN-1 eval set: corrigendum date/EMD changes detected with precision ≥ 0.95 and recall ≥ 0.90; 0 unverified changes auto-applied; GePNIC fixtures parse with grand-total equality; `boq_findings` show 0 false `amount_mismatch` on clean fixtures. |
| B (S4) | `test_medium_msme_no_emd_exemption_consistent` passes; final check false-positive leak rate 0 on 30 gold packs; every pre-bid row has a verified quote; brief p95 latency < 300 ms; no paid stage charges a not-ready tender. |
| C (S7) | Tenant/company isolation suite green; a consultant can triage 5 clients in one action; no query without `company_id` scope (grep check in review). |
