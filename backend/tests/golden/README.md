# Golden NITs

Tender documents with the facts a person read from them, used to catch the reading getting worse.

## synthetic/ (runs in every test run)

29 texts written by hand in the layouts Indian authorities use (CPWD, state PWD, NHAI, Railways, GeM, municipal,
jal nigam, PSU supply, services, Hindi, scan noise, corrigenda, percentage rate, reverse auction), plus two papers that
are not tenders. `gold.json` holds the expected facts; a form feed separates pages.

**These are synthetic.** Names, numbers and tenders are invented, and the same person wrote the texts and tuned the
rules on them, so a high score here shows that nothing broke. It does not show how well real notices are read. Real
NITs with labels checked by a second person must join this set before any accuracy figure is quoted to anyone.

    cd backend
    .venv/bin/python -m app.evals.golden --misses          # rules only: free
    .venv/bin/python -m app.evals.golden --llm --misses    # adds the full AI extraction: needs an AI key, costs money

`tests/test_golden_rules.py` fails the build when accuracy drops below its threshold.
To add one: put `<name>.txt` in the folder and its facts in `gold.json`. Leave a field out if it should not be
scored; write `null` if the notice does not state it (then any value counts as wrong).

## Real PDFs (live, optional)

Add a pair per tender, never real company data:

    tests/golden/<name>.pdf
    tests/golden/<name>.expected.json   {"title_contains": "road", "min_requirements": 5, "closing_year": 2027}

Run (spends real LLM money, a few paise per document):

    RUN_LIVE_TESTS=1 backend/.venv/bin/pytest backend/tests/test_golden_nits.py -q

Without the env var, or with no pairs here, the test is skipped.
