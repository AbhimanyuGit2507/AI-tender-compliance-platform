# Golden NITs

Real tender documents with the facts a person read from them, used to catch the AI reading getting worse.

Add a pair per tender, never real company data:

    tests/golden/<name>.pdf
    tests/golden/<name>.expected.json   {"title_contains": "road", "min_requirements": 5, "closing_year": 2027}

Run (spends real LLM money, a few paise per document):

    RUN_LIVE_TESTS=1 backend/.venv/bin/pytest backend/tests/test_golden_nits.py -q

Without the env var, or with no pairs here, the test is skipped.
