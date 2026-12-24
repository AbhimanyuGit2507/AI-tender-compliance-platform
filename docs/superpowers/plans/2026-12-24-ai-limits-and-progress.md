# AI limits and visible progress

**Goal:** real tenders are read on the current AI plan, and every wait shows what is happening, how long it has taken and how long is left.

## What the production log showed (24 Dec 2026)

1. The AI account allows 8,000 tokens a minute per model. The limit counts the prompt plus the space reserved for the answer. A 14-page notice asked for about 12,000, so every attempt was refused and no retry could help.
2. Page reading took 2 min 13 s for 14 pages. `find_tables` runs a layout model on every page; it is over 90% of the time.
3. The local model (Ollama) was tried on the server, where it does not exist.
4. A failed read could only be uploaded again, although its files are stored.

## Decisions

- `services/pace.py` learns each model's per-minute limit from the provider's own answers, sizes the reserved answer to fit, waits for room instead of failing, and picks the model that is free soonest. On an account with high limits nothing changes.
- Extraction uses smaller batches when the limit is small, asks for compact JSON, splits up to three times, and keeps finished answers so a retry continues.
- Tables are looked for only on pages that can hold a fact the text did not give. `cmp` runs on 80+ real notices must show no changed fact.
- `services/progress.py` keeps live progress in memory (reads run in the web process). Percent is time spent / (time spent + time left), and never goes back.
- Screens: `Working` (bar, elapsed, time left) where work can be measured or timed; `Thinking` (words and elapsed) where it cannot.

## Tasks

- [x] pace + router + tests
- [x] extraction batches, resume, tables + tests
- [x] progress for reads, imports and bid files, API + tests
- [x] `Working` / `Thinking` and every waiting spot + tests
- [x] "Read again" for a failed read
- [ ] all four checks, deploy, live read of a multi-page notice
