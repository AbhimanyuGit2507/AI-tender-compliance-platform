"""A7: retired model ids are never defaults and are refused in production."""
from pathlib import Path

import pytest

from app.core.config import Settings
from app.core.retired_models import RETIRED_MODELS

ROUTER_SRC = Path(__file__).resolve().parents[1] / "app" / "services" / "llm_router.py"


@pytest.fixture(autouse=True)
def _clean_model_env(monkeypatch):
    for k in ("APP_ENV", "MODEL_FAST_TEXT", "MODEL_REASONING", "MODEL_MULTIMODAL_OCR", "LLM_PROVIDER"):
        monkeypatch.delenv(k, raising=False)


def test_no_retired_model_defaults():
    s = Settings(_env_file=None)
    for v in (s.model_fast_text, s.model_reasoning, s.model_multimodal_ocr):
        assert v not in RETIRED_MODELS
    assert s.model_fast_text == "openai/gpt-oss-120b"
    assert s.model_reasoning == "openai/gpt-oss-120b"
    assert s.model_fallback_gemini == "gemini-3.5-flash-lite"
    assert s.model_fallback_groq == "qwen/qwen3.8-27b"


def test_openrouter_defaults_are_active_models(monkeypatch):
    for k in ("FAST_TEXT", "OCR", "REASONING", "AUDIT"):
        monkeypatch.delenv(f"OPENROUTER_MODEL_{k}", raising=False)
    s = Settings(_env_file=None)
    assert s.openrouter_model_fast_text == s.openrouter_model_ocr == "google/gemini-3.5-flash-lite"
    assert s.openrouter_model_reasoning == s.openrouter_model_audit == "google/gemini-3.6-flash"


def test_production_refuses_retired_model(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("MODEL_FAST_TEXT", "llama-3.3-70b-versatile")
    with pytest.raises(ValueError, match="retired"):
        # Satisfy the other production guards so this test isolates the retired-model check.
        Settings(_env_file=None, app_secret_key="x" * 48, brevo_api_key="xkeysib-test")


def test_development_tolerates_retired_model(monkeypatch):
    monkeypatch.setenv("MODEL_FAST_TEXT", "llama-3.3-70b-versatile")
    assert Settings(_env_file=None).model_fast_text == "llama-3.3-70b-versatile"


def test_no_hardcoded_fallback_model_ids():
    src = ROUTER_SRC.read_text()
    assert "qwen/qwen3.8-27b" not in src
    assert not [m for m in RETIRED_MODELS if m in src]
