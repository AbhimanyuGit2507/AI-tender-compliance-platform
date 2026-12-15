# Backend services audit (read-only)

Scope: `backend/app/services/*` (except llm_router.py, email_service.py) + `backend/app/workers/*`. Callers checked in `app/api`, `tests`.
Paths below are relative to `backend/`.

Deploy context (render.yaml): env vars = ENVIRONMENT, PORT, CORS_ORIGINS, DATABASE_URL, SECRET_KEY, GROQ_API_KEY, BREVO, RAZORPAY only. No REDIS_URL, STORAGE_BACKEND, OPENROUTER/GEMINI keys in render.yaml (dashboard may differ). So the defaults apply: `redis_url=redis://localhost:6379/0` (`app/core/config.py:38`) and `storage_backend=local` (`config.py:43`). Data sits on an ephemeral disk, and OCR is skipped (`ingestion.py:532-535`).

---

## 1. Actual pipeline, stage by stage

### 1.0 Upload: `app/api/tenders.py:34-196` `upload_tender`
- Optional auth. Anonymous callers get a random `tenant_id=uuid.uuid4()` (`tenders.py:56`).
- Extension allow-list includes `.zip` and `.xls` (`tenders.py:30`). Ingestion supports neither: `.zip` goes to "Unsupported file type" (`ingestion.py:266-269`), and openpyxl cannot read `.xls`.
- 50 MB cap is checked only after a full `await file.read()` (`tenders.py:81-83`), so the whole file sits in RAM first.
- The category comes from the filename (`tenders.py:90-105`).
- `storage.put` then commits Tender + TenderDocument (`tenders.py:109,135`).
- Dispatch: `is_redis_available()` is a sync ping with 0.3 s timeout (`redis_events.py:27-38`).
  - Redis up: `ingest_document_task.apply_async` (Celery).
  - Otherwise: bare `asyncio.create_task(run_direct_ingestion(...))` (`tenders.py:168`).
  - No reference is kept, no semaphore, no queue.
  - On Render (no Redis) every doc runs in-process, all concurrently.

### 1.1 Background runner
- **In-process (prod path):** `run_direct_ingestion` (`ingestion.py:1039-1147`).
  - Marks `processing`, then `storage.get`, then `IngestionEngine.ingest_document` inside one `db_session()` transaction (commit on exit).
  - It then calls `app.api.compliance.evaluate_compliance_for_tenant` (`ingestion.py:1104`). That is a service-to-API-layer import.
  - Then it publishes 100%.
  - On error: status `FAILED`, doc `error`, and no credit release (unlike the Celery path).
- **Celery path:** `workers/tasks_ingestion.py:21-113`.
  - Runs `asyncio.run(_run())` per task (`:73`). The async engine/pool is shared across `asyncio.run` loops in the same worker process, which risks "attached to a different loop" errors on the 2nd task.
  - It does NOT run auto-compliance, unlike the direct path.
  - On failure: sets FAILED, inserts a `RELEASE +25` credits ledger row with `idempotency_key=f"release:{tender_id}:{doc_id}"` (`:98-105`), then `self.retry`.
  - On the 2nd failure the unique key (`models.py:506`) makes the cleanup commit fail. The FAILED status update is rolled back with it, and the error is swallowed (`:110-111`).
  - Retries may then succeed after the status was already flipped to FAILED.
- `workers/tasks_generation.py:5-8`: the `compile_bid_document_task` body is `pass`. It is a stub.
- `celery_app.py`: queues fast/heavy. render.yaml has no worker, so this is dead in prod.
- **Restart behaviour:**
  - In-flight `create_task` work dies with the process. Render free spins down after idle or redeploy.
  - Local uploads are lost (ephemeral disk).
  - "Recovery" is a side effect of `GET /api/tenders` (`tenders.py:216-257`): any tender `processing|pending` with `updated_at` older than 3 min is re-ingested via `create_task`, or marked error if the file is gone.

### 1.2 Hash + cache: `ingestion.py:181-249`
- `sha256_file` runs on the event loop.
- Global `ParsedArtifact` cache keyed by sha256, with no tenant scope (by design).
- On a cache hit, the cached LLM facts are reused. That includes regex-fallback facts produced when the LLM was down or stubbed, so a transient failure is cached forever (`_save_artifact` `ingestion.py:922-942`, `on_conflict_do_nothing`).

### 1.3 Extract
- PDF: `_extract_pdf` (`ingestion.py:419-472`) runs PyMuPDF in `asyncio.to_thread` (good).
  - Every page's text is extracted.
  - `find_tables` runs on the first 15 pages only if >25 pages.
  - Block bboxes are taken for the first 50 pages.
  - No page cap.
- DOCX: `_extract_docx` gives a single "page", paragraphs only. Tables are dropped (`:477-482`).
- XLSX: `_ingest_boq` (`:486-521`). See 1.7.

### 1.4 Classify: `document_classifier.classify_document` (regex only)
Called at `ingestion.py:273` on the first 5 pages. This runs **before OCR** (`:339`).
- Scanned NIT: empty text gives `<40 words` and `invalid_empty` (`document_classifier.py:179-188`), so the doc is rejected unless the filename contains `nit|tender|rfp`. OCR never gets a chance.
- Order of checks puts ID/statutory rules ahead of NIT rules. False positives on real NITs:
  - `driving licen[sc]e` anywhere means `identity_other` (`:47,130`). NITs list personnel licences.
  - `"passport" in fname`, `"voter" in fname` also trigger it (`:130`).
  - PAN: `income tax department` + any `[A-Z]{5}[0-9]{4}[A-Z]` (`:37,40,117`).
  - `is_pan_fname = "pan" in fname_lower` (`:115`) matches "company", "panel", "expansion", "japan". Together with one PAN regex hit, the doc is rejected.
  - Statutory: `goods and services tax` + `udyam registration` (`:51,55,142`). Both are common in NIT eligibility/MSE clauses, so the NIT is rejected as "company_statutory".
  - Aadhaar: `\b\d{4}\s+\d{4}\s+\d{4}\b` (`:33`) matches table numbers. With `enrolment no` it is rejected.
- Rejection writes Tender `invalid_document` and returns. BOQ xlsx is never classified.

### 1.5 Lexical sieve: `lexical_sieve.sieve_pages` (`ingestion.py:330`)
- Top 20 pages + first 3.
- The keyword regex has **no word boundaries** (`lexical_sieve.py:143-150`). So `pan` matches "company", `cin` "including", `nit` "unit/community", `gem` "management", `bis` "basis", `pq`, `emd`, `is:` and so on. Scores are noisy.
- Scanned = `<100 chars` (`:167-168`).

### 1.6 OCR: `_ocr_scanned_pages` (`ingestion.py:525-563`)
- "OCR" means multimodal LLM (`self.llm.ocr_page`). No tesseract; nothing OCR-related is in requirements.txt.
- Skipped entirely unless OpenRouter/Gemini keys exist (`:532-535`). Not in render.yaml.
- Runs `fitz.open` + `get_pixmap` at 150 DPI **on the event loop** (`:537-546`). Sequential, **unbounded page count** (a 300-page scan means 300 LLM calls).
- The sieve ran before OCR, so OCR'd pages score 0 and are never selected for fact extraction (except pages 1-3). OCR text only reaches chunks.

### 1.7 Fact + requirement extraction: `_extract_tender_facts` (`ingestion.py:609-800`)
- Only for categories `nit|technical|financial|tender` (`:344`). Corrigendum docs get **no** extraction.
- Raw tender text is pasted into the prompt (`:621`, up to `max_extraction_tokens*4` = 128k chars). No delimiting or injection guard.
- `_repair_and_parse_json` (`:566-605`) is heuristic brace-closing.
- No schema/type validation. `TenderFacts(**cleaned_data)` accepts any types. Downstream crash points:
  - `facts.red_flag_count * 5` (`:981`): if the LLM returns a string, `score - "xx..."` raises TypeError and the whole ingestion fails.
  - `f"₹{facts.tender_fee_inr:,.0f}"` (`:989`) with a string value raises ValueError.
  - `numeric_value` strings go into a Float column and fail at flush.
- Unit heuristics: `normalize_tender_value_to_inr` (`:93-107`) treats any value `< 50,000` as crores. A genuine ₹45,000 RFQ becomes ₹4.5 bn. `normalize_emd_to_inr` (`:110-123`) does the same for <500.
- **Regex fallback fabricates requirements** when the LLM fails:
  - `:776-785` writes the turnover snippet text itself (`"Average annual turnover shall not be less than Rs. X Crore"`) and a hardcoded `"clause_ref": "Clause 3.1"`.
  - `:788-798`: if the word "similar" appears anywhere, it adds a requirement `"Bidders must have completed similar works under 1x80, 2x50 or 3x40 rules"`, `clause_ref "Clause 4.1"`, `numeric_value = estimated or 360000000.0`.
  - These are presented as `exact_snippet` ("exact verbatim text") but are invented.

### 1.8 Chunk + embed: `_chunk_and_embed` (`ingestion.py:804-880`)
- 400-word windows, 80 overlap, per page (never spanning pages).
- `clause_ref` and `section_path` are **never set** on KnowledgeChunk (`:842-853`).
- `MAX_CHUNKS = 280` silently truncates (`:860-862`). Roughly the first 100-140 pages are retrievable; later pages (often BOQ/SCC/annexures) are dropped with no log.
- Embedding: fastembed in `to_thread`, batches of 16, `gc.collect()` on the event loop per batch (`:873`).
- Embedding failure: chunks are inserted with NULL embedding and a warning (`:874-875`). Since FTS is dead (see RAG), those docs become unretrievable.
- `is_superseded=is_corrigendum` (`:852`). **Corrigendum chunks are inserted already superseded**, and RAG filters them out by default (`rag_hybrid.py:250`). This is the inverse of the intent.
- bbox: picks the first block whose text is contained in the chunk, else block 0 (`:831-840`). Approximate, not a real citation bbox.

### 1.9 Requirements persisted: `_persist_requirements` (`:884-912`)
- No dedupe or delete-before-insert, and no unique constraint on chunks or requirements. Every re-ingest (stale recovery `tenders.py:231`, `/process` `tenders.py:548-560`) **duplicates** chunks and requirements.

### 1.10 BOQ: `_ingest_boq` (`ingestion.py:486-521`)
- `load_workbook` in a thread, without `read_only=True`, so the full workbook is in memory. xlsx is a zip, so this is a zip-bomb / OOM path on 512 MB.
- Fixed column positions `[no, desc, unit, qty, rate, amount]` from row 2 on every sheet. No header detection.
- Row iteration runs on the event loop.
- **Returns without setting Tender status** (`:259-265`). The tender stays `processing` (set at `:1076-1079`), so every `GET /api/tenders` after 3 min re-ingests it and **duplicates BOQ items** each time. Same for `.zip` and other unsupported files (`:266-269`).

### 1.11 Eligibility / compliance
- `app/api/compliance.py:323 evaluate_compliance_for_tenant` (deterministic, uses procurement_math). It is auto-run only on the direct path (`ingestion.py:1101-1111`).
- Similar-work evaluation uses the **tender estimated value with a hardcoded 3/2/1 rule** (`compliance.py:385-386`), not the extracted requirement threshold.
- A turnover requirement without a threshold means COMPLIANT if turnover > 0 (`compliance.py:~412-415`).
- MSME EMD: `check_msme_exemption` (`procurement_math.py:280-283`) says EMD is waived for **all** categories incl. Works. `check_bank_guarantee_and_emd` (`procurement_math.py:478-485`), used by the bid-compiler audit, says the waiver is **disallowed** for Works. The compliance matrix and the audit contradict each other.

### 1.12 Corrigendum
- No code anywhere creates `CorrigendumChange` rows. `grep "CorrigendumChange("` finds only the model.
- `POST /api/corrigendum/{id}/apply` (`app/api/corrigendum.py:52-104`) iterates an always-empty table. Its chunk matching uses `KnowledgeChunk.clause_ref.ilike(...)`, which is always NULL, so it would match nothing anyway.
- Net effect:
  - Corrigendum docs are uploaded but get no facts extracted.
  - Their chunks are hidden from RAG.
  - Nothing is superseded.
  - `clause_graph`, `voice_briefing`, swarm red-team and the bid-compiler corrigendum check all see 0 corrigenda.

### 1.13 Bid compiler: `bid_compiler.BidCompilerService` via `app/api/generation.py:39-220`
Inline in the request. The Celery generation task is a stub.
- Deterministic templates.
- LLM narrative: `generate_technical_methodology`, `generate_qc_and_hse_plan`. Called sequentially, no try/except, no `tenant_id`/`tender_id` passed, so no cost attribution (`bid_compiler.py:390-397,422-428`).
- `compile_to_docx` is sync in an async route (`generation.py:181`).
- `run_two_layer_audit`. Details in §3.

---

## 2. Feature-theater verdicts

| service | real? | wired | tested | verdict |
|---|---|---|---|---|
| monte_carlo_ptw | real numpy MC, made-up priors | `POST /api/advanced/{id}/monte-carlo-ptw` (`advanced_ai.py:69-96`) | `tests/test_advanced_ai.py:46-71` (shape/threshold only) | Honest-ish math, invented inputs |
| mock_committee | thin LLM prompt + canned fallback | `POST /api/advanced/{id}/mock-committee` (`advanced_ai.py:99-124`) | `test_advanced_ai.py:119-142`, `:216-224` (passes on fallback) | Theater |
| swarm_review | 5 LLM calls (gather of 4 + arbiter) with fake-PASS fallbacks | `POST /api/advanced/{id}/swarm-review` (`advanced_ai.py:51-66`) | only via API smoke `test_advanced_ai.py:~226-231` | Dangerous theater |
| voice_briefing | f-string template, no audio/TTS/Gemini Live | `GET /api/advanced/{id}/voice-briefing` (`advanced_ai.py:127-153`) | `test_advanced_ai.py:102-114` | Theater |
| visual_drawing_detector | PyMuPDF path/image counts; no CV; "vision" never called | **unwired** (no API import) | `test_advanced_ai.py:75-98` | Stub + fabricated output |
| clause_graph | keyword filter + weight sort | `GET /api/advanced/{id}/precedence-graph` (`advanced_ai.py:156-166`) | API smoke only | Theater + IDOR |
| procurement_math | real deterministic formulas, some invented thresholds/citations | compliance.py:127,136,386,464,492; bid_compiler.py:655-672; discovery.py (router disconnected) | `tests/test_procurement_math.py` | Mostly real; JV + corrigendum-impact solvers are prod-dead |
| lexical_sieve | real regex scorer | ingestion.py:45,127,330 | `tests/test_lexical_sieve.py` | Real but sloppy (no `\b`) |

### monte_carlo_ptw.py
- Competitor discounts are i.i.d. `np.random.normal(0.14, 0.035)` (`:71-75`). The defaults `authority_mean_discount=0.14` and `authority_std_dev=0.035` (`:55-56`, `advanced_ai.py:38-39`) are made up. No historical bid data, unseeded RNG, no correlation between bidders.
- Comment says "0.5% steps" but the code uses `np.arange(0.0, 26.0, 1.0)` (`:84-85`).
- ALB: `is_alb = bool(rebate_pct > 15.0)` citing "CPWD Works Manual Section 17.5" (`:97-99`). The citation is unverified/hardcoded.
- Fallback invents a result: `optimal_rebate_percent ... else 12.0`, `win_probability ... else 75.0`, margin `8.5` (`:125-128`).
- Endpoint defaults: est value `50_00_00_000.0` when missing (`advanced_ai.py:84`), base cost `est*0.82` (`:85`).
- Up to 50k×25 normal draws, sync on the event loop (`advanced_ai.py:95`).

### mock_committee.py
- A fictional named persona, "Er. V. K. Sharma", is hardcoded (`:86,105,114`).
- Canned fallback question asserts facts not in evidence: `"The committee notes your similar work certificate from 2023 ... specialized piling works"` (`:115`).
- User-controlled `contractor_response` and `chat_history` go into the prompt with no length cap. That is prompt injection plus cost abuse (`:55-74`).
- `json.loads(resp.text)` with no field validation. `risk_level` is not constrained to its enum.

### swarm_review.py
- Every lens falls back to **PASS / LOW with fabricated "verified" claims** on any exception:
  - `"Standard CPWD statutory terms verified; no fatal debarment traps detected."` (`:171`)
  - `"Cover 1 price isolation verified ..."` (`:229`)
  - `"Similar works qualifications meet CPWD 3/2/1 thresholds", "Machinery commitments verified"` (`:292`)
  - `"Corrigenda acknowledgments verified", "Bid validity alignment confirmed"` (`:351`)
- Arbiter fallback: `score = 55 if has_crit else 88; verdict = ... "BID READY"` (`:422-423`). So when all LLM calls fail (stub, no key, rate limit), the user gets **"BID READY", score 88**.
- An exception is easy to trigger: `r.exact_snippet[:200]` (`:122,238`) raises TypeError when `exact_snippet` is NULL, which sends that lens to the fake PASS.
- `total_cost_inr=5.50` is hardcoded (`:440`). `total_latency_ms=3800` is hardcoded, then overwritten.
- Category filters `("mandatory","legal","financial","general")` and `("technical","experience","equipment")` (`:121,237`) don't match the extractor's categories (`machinery`, `certificate`, `personnel` are never reviewed).

### voice_briefing.py
- Not voice: returns a string, `duration_estimate_seconds=45` hardcoded (`:82`).
- Asserts a falsehood in every script: `"All standard statutory affidavits and technical methodologies are prepared."` (`:69`).
- Defaults: turnover 25 Cr / commitments 12 Cr (`:42-43`, `advanced_ai.py:130-131`), est value 50 Cr (`:46`), period 2 yr (`:48`). Capacity is computed on fake inputs unless the user supplies them.
- Corrigenda count is always 0 (§1.12).

### visual_drawing_detector.py
- "CV" means `len(page.get_drawings())`, `len(page.get_images())` and landscape thresholds (`:52-65`).
- `extract_drawing_specs(use_vision_api=...)` ignores the flag. The LLM router is imported but unused (`:16,84-122`).
- Hallucinated defaults:
  - `"title_block": "Structural General Arrangement Drawing"`, `"dimensional_tolerances": "Per IRC / IS:456 standards"` (`:103-106`).
  - If nothing is detected: `["Structural Steel", "Reinforced Cement Concrete"]` (`:119-120`).
  - `"m30" in text` gives the label "Design Mix Concrete (M35/M40)" (`:114-115`).
- `fitz` docs are never closed (`:44,94`). All sync.

### clause_graph.py
- **Cross-tenant IDOR.** The service queries `TenderRequirement` and `CorrigendumChange` by `tender_id` only (`:65-73`). The endpoint (`advanced_ai.py:156-166`) never checks tender ownership, so any logged-in user can read any tenant's requirement snippets by tender UUID.
- Matching: `any(w in full_text for w in topic_lower.split())` (`:81,94`). Substring on any word, so "of"/"the" match everything.
- SCC detection is `"scc" in text` (`:82`). Everything else is GCC weight 20, so with >1 match the "winner" is arbitrary DB order and `is_conflicted=True`.
- Fabricated legal citation: `"Per CPWD Manual Section 14.1 and Supreme Court procurement precedence rules"` (`:125`).
- Corrigenda table is always empty, so the top precedence tier is never exercised.

### procurement_math.py
Real formulas, but with these problems:
- Inflation hardcoded at `enhancement_rate=0.10` compound (`:68,160`). CPWD practice is typically ~7%/yr simple; should be configurable per NIT.
- `check_msme_exemption` (`:280-283`):
  - Claims MSME EMD waived for Works.
  - Claims `"Performance Security reduced to 3% (from 5-10%)"` for MSME. That was a time-bound COVID relaxation, not an MSME rule.
  - Contradicts `check_bank_guarantee_and_emd` (`:478-485`).
- `check_bank_guarantee_and_emd`:
  - `sfms_needed = is_works and emd_amount_inr >= 500000` (`:491`) is an invented threshold.
  - "CPWD Works Manual Sec 18.2" (`:482`) is an unverified citation.
- JV solver (`:332-429`): 50%/25% turnover and solvency splits, solvency `0.40 * tender_val` "typically" (`:397-400`). These are heuristics presented as CPWD Clause 4.3. Prod-dead (tests only).
- `calculate_corrigendum_impact` (`:589-645`): `f"...{revised_period_months:.0f} mo..."` (`:621`) raises TypeError when only `revised_tender_value` is passed and the disqualification branch fires. Prod-dead.
- `Any` is used (`:585`) but not imported. Harmless only because of `from __future__ import annotations`.
- `audit_cover1_commercial_leak` (`:528-571`): flags **any** `₹/INR/Rs` amount not within 30 chars of a small exclusion list. In bid_compiler it is run over all sections, including Form B turnover tables, Form E commitments and the LLM methodology. The methodology prompt itself injects `Estimated Value ₹X Crores` (`bid_compiler.py:368`), so the result is a near-certain false-positive "CRITICAL DISQUALIFICATION RISK".

### lexical_sieve.py
- Real. No `\b` (`:148`), giving false matches as in §1.5. Density bonus divides by `max(char_count/1000, 0.1)` (fine).
- `extract_cross_refs` output is stored, but the RAG cross-ref join needs `clause_ref`, which is never populated. Dead downstream.

---

## 3. Defects (file:line)

### Blocking / sync in async
- `ingestion.py:537-546`: `fitz.open` + `get_pixmap` render on the event loop, per scanned page.
- `ingestion.py:181`: sha256 of up to 50 MB on the loop.
- `ingestion.py:497-517`: openpyxl row iteration on the loop.
- `ingestion.py:330-335`: sieve regex over all pages on the loop.
- `ingestion.py:873`: `gc.collect()` per embed batch on the loop. Also `ingestion.py:471` (in thread, OK).
- `redis_events.py:27-38`: sync Redis ping (0.3 s) from async callers (`tenders.py:140`, `redis_events.py:153`). A new client/pool is created each call and never closed.
- `redis_events.py:87-92`: sync `redis.publish/set` from async ingestion progress (`ingestion.py:1060-1066`). `get_sync_redis` (`:41-44`) has **no socket timeout**, so it can stall the loop. A new pool is created per publish (leak).
- `storage.py:39,44,53`: local `write_bytes`/`read_bytes`/`unlink` sync.
- `advanced_ai.py:95` (monte carlo), `generation.py:181` (`compile_to_docx`): sync CPU on the loop.
- Good: `_extract_pdf` (`ingestion.py:255`), fastembed (`embeddings.py:45`), flashrank (`reranker.py:63`), R2 boto3 all use `to_thread`.

### Memory (512 MB)
- fastembed bge-small ONNX singleton, lazily loaded (`embeddings.py:28-38`, threads=1, good) plus startup warm-up (`main.py:51`). Roughly 150-250 MB resident.
- FlashRank is loaded on the first RAG query (`reranker.py:31-42`). It is **not pre-downloaded in the Dockerfile** (only fastembed is), so it downloads at runtime after every cold start.
- No lock on lazy loads (`embeddings.py:29`, `reranker.py:32`). Warm-up and the first ingest can double-load.
- If flashrank init fails, `_ranker=None` and the load is retried on every query (`reranker.py:39-42`).
- No concurrency limit: one `create_task` per uploaded doc (`tenders.py:168`), stale recovery (`:231`) and `/process` (`:550`). Each holds the file bytes plus a fitz doc plus the page IR. A multi-file 50 MB upload leads to OOM, restart, and lost work.
- `_memory_status` dict grows unbounded (`redis_events.py:23,79`).
- Entire page IR (all text + bboxes) is stored in one JSONB row (`ingestion.py:930-941`).
- `services/__init__.py:1-27` eagerly imports llm_router, ingestion, rag and others. Importing any service pulls in everything.

### Large PDFs / archives
- No page cap. OCR is unbounded per page (`ingestion.py:540`). Chunks are silently capped at 280 (`:860`).
- zip-bomb: docx/xlsx are decompressed by python-docx / openpyxl (non-read-only) with no size guard (`ingestion.py:479,495`).
- `.zip` is accepted at upload (`tenders.py:30`) but unsupported in ingestion (`ingestion.py:266`). `.xls` is accepted but openpyxl can't read it.
- Encrypted PDFs give empty text and are rejected as `invalid_empty`.

### Path traversal / exposure
- `make_storage_key` sanitises the filename (`storage.py:105-109`). `LocalStorageBackend` has no containment check (`storage.py:37,44,51`), but keys only come from `make_storage_key`/DB. Low risk.
- **`/storage` is mounted as public StaticFiles with no auth** (`main.py:236-243`). Uploaded tenders and generated bid packages can be fetched by anyone with the key (`{tenant}/{tender}/{8hex}_{name}`). IDs leak in API responses; the 8 hex chars are 32 bits.
- Mount dir `settings.storage_local_path` (relative to CWD) may differ from the backend's resolved path (`storage.py:23-33`).

### SSRF
- None in scope. There are no user-supplied URLs. Letterhead data-URLs are base64-decoded only (`bid_compiler.py:469-477`).

### Prompt injection (tender text and user input into LLM)
- `ingestion.py:621`: raw NIT text in the extraction prompt. It can steer requirements, red_flags and readiness score.
- `rag_hybrid.py:437-442`: retrieved chunks in the prompt, no delimiting.
- `mock_committee.py:55-74`: user `contractor_response` / `chat_history`, unbounded.
- `swarm_review.py:122,181,238,241,301`: DB fields that originally came from LLM-extracted tender text.
- `bid_compiler.py:364-371,687-701`.
- None of these has an output allow-list beyond `json.loads`.

### Timeouts / retries / idempotency
- LLM calls rely on the router (120 s timeout per client). Ingestion can hold one DB transaction/connection for the whole run, including OCR and LLM (`ingestion.py:1088-1122`).
- Re-ingest is not idempotent (no delete-before-insert, no unique `(doc_id, chunk_index)`): `ingestion.py:878,910,519`.
- Stale recovery re-ingests while the original run is still going: cutoff is 3 min and `updated_at` is only bumped at start (`tenders.py:217-242`, `models.py:152-154`). The result is duplicate data, double LLM cost and double memory.
- BOQ/unsupported docs never finalise Tender status, so they loop forever (`ingestion.py:259-269`).
- Celery release-credit idempotency conflict swallows the FAILED status update (`tasks_ingestion.py:98-111`). The direct path never releases credits (`ingestion.py:1123-1147`).
- SSE `done` fires when `percent >= 100` (`redis_events.py:74`), and each doc emits 100 (`ingestion.py:264,401`). A multi-doc upload stream ends after the first doc.
- SSE endpoint is unauthenticated with no tenant check (`tenders.py:500-521` into `redis_events.py:141`). It leaks progress, error strings and classification reasons for any tender UUID, and holds a 300 s stream with DB polling every 15 s.

### Tenant filters in service queries
- `rag_hybrid.py:261,275,289,323-324`: tenant + tender filtered. OK.
- `clause_graph.py:65-73`: **no tenant filter, and the caller has no ownership check.** IDOR.
- `swarm_review.py:85-93`: tender-only, but ownership verified at `:74-79`. OK.
- `advanced_ai.py:143-145` (voice): ownership verified. OK.
- `ParsedArtifact` cache is global across tenants (`ingestion.py:916-920`). By design, but it shares cached LLM outputs, including stub/fallback output.
- `corrigendum.py:80-95` (API): updates by id/tender without tenant, gated by a tenant-filtered (empty) change list.

### N+1 / query shape
- `tenders.py:220-222`: per-tender doc query in the list loop, plus `storage.get` of full file bytes just to check existence (`:229`).
- `corrigendum.py:77-97`: one UPDATE per change.
- RAG: the vector CTE uses `ROW_NUMBER() OVER (ORDER BY embedding <=> ...)` with tenant/tender predicates. HNSW is likely bypassed (filtered scan). Fine at small scale.

### Swallowed exceptions
- `ingestion.py:441-442,459-460` (tables/bboxes), `:559-560` (OCR), `:682-683` (LLM extraction leads to fabricated regex facts), `:874-875` (embeddings leads to NULL vectors), `:1110-1111` (auto-compliance), `:1145-1146`.
- `swarm_review.py:165,222,285,344,419` (fake PASS). `mock_committee.py:111`. `reranker.py:105-107`. `bid_compiler.py:727-728`.
- `audit_service.py:90-92`: on a shared session, a failed flush leaves the parent session in a failed state while returning None.
- `tenders.py:243-244`.

### Hardcoded values
- 120-day bid validity in cover letter / validity declaration, ignoring `tender.bid_validity_days` (`bid_compiler.py:76,141`).
- Form C pre-fills a document the **employer** must issue, with `LD Levied: NIL`, `[x] Outstanding`, `"completed satisfactorily without any arbitration"` (`bid_compiler.py:240-242`).
- Form D marks every machine `1 No / Owned by Bidder / Good / Working` (`:265`).
- Form E writes a NIL commitments row when none exist (`:285`).
- These are false declarations unless the user edits them, and the audit does not flag them because they are not `[[ACTION REQUIRED]]`.
- Form B default FY years `2023-24..2021-22` (`:178-182`).
- `tender_cat = getattr(self.tender, "category", "works")`: Tender has no `category` column, so it is always "works" (`bid_compiler.py:666`). Also `is_msme=True` is hardcoded (`:671`).
- `RRF_K`, chunk sizes, `MAX_CHUNKS=280`, `top_n=20`, 150 DPI, stale cutoff 3 min.

### Dead code
- `workers/tasks_generation.py` (stub).
- Celery in prod.
- `visual_drawing_detector.py` (unwired).
- `check_joint_venture_qualification`, `calculate_corrigendum_impact` (tests only).
- `discovery.py` callers (router disconnected).
- RAG FTS component: `search_vector` is never populated. No trigger or generated column, and the migration `alembic/versions/0001_initial_schema.py` is a 0-byte file; schema comes from `create_all` (`main.py:62`).
- Trigram + cross-ref expansion: `clause_ref` is never set on chunks.
- Corrigendum apply (no producers).

### LLM output validation / citations / hallucination guards
- Extraction: no schema, no type coercion, no check that `exact_snippet` appears in the source text. The regex fallback invents snippets (`ingestion.py:776-798`).
- RAG citations are just the top-k retrieved chunks (`rag_hybrid.py:167-176`). There is no check that the answer's `[Source n]` tags exist or support the claims.
  - "Grounded citation verification" in the docstring (`:15`) is not implemented.
  - Confidence comes only from retrieval scores (`:179-184`).
  - Without LLM keys, the router returns a stub string as the "answer" (`tests/test_10_out_of_10_rag.py:51-62`).
- Bid-compiler Layer-B audit:
  - Reads `sections.get('qc_plan')`, but generation stores the key `qc_and_hse_plan` (`generation.py:141` vs `bid_compiler.py:701`). The QC plan is never audited.
  - `r.exact_snippet[:250]` raises on NULL (`:687`). Caught and swallowed, so Layer B is silently skipped.
- Swarm/mock: `json.loads` only. Enums are not validated. Fallbacks fabricate.

---

## 4. Ratings (1-10)
- **Pipeline quality: 3.**
  - Extraction/chunk/embed basics work for clean digital NITs.
  - The classifier rejects many real NITs and all scanned ones.
  - OCR is effectively off in prod and unbounded when on.
  - No LLM schema validation (type drift crashes ingestion).
  - Fabricated fallback requirements, 280-chunk truncation, corrigendum flow non-functional, BOQ is naive.
- **RAG quality: 3.** In practice it is pgvector cosine over truncated chunks plus FlashRank rerank. FTS, trigram and cross-ref legs are dead, corrigendum chunks are hidden, and citations are unverified. Tenant filtering is correct.
- **Reliability of background work: 2.**
  - Untracked `asyncio.create_task`, no concurrency cap on 512 MB, ephemeral disk.
  - Recovery is triggered by a GET and re-runs live jobs, with non-idempotent inserts (duplicates).
  - BOQ/zip loop forever.
  - Celery path diverges (no auto-compliance, broken retry cleanup) and has no worker deployed. Sync Redis on the event loop.
- **Feature-theater honesty: 2.**
  - procurement_math and lexical_sieve are real.
  - monte_carlo is real code on invented priors.
  - voice_briefing has no voice; visual detector has no CV and returns fabricated specs; clause_graph is keyword matching with a fake legal citation.
  - swarm_review returns "BID READY / 88" with fabricated "verified" findings when LLMs fail.
  - Tests only assert response shape, so the fallbacks always pass.
