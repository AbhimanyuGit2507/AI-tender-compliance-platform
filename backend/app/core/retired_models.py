"""Model ids the providers have retired (or that the AI plan forbids). Never a default; refused in production."""

RETIRED_MODELS: frozenset[str] = frozenset({
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "gemini-1.5-pro",
    "gemini-1.5-flash",
    "gemini-2.0-flash",
    "gemini-2.0-flash-001",
    "google/gemini-2.0-flash-001",
    "gemini-2.5-pro",
    "gemini-2.5-flash",
    "anthropic/claude-3.5-sonnet",
    "openai/o3-mini",
    "qwen/qwen3-32b",
    "meta-llama/llama-4-scout-17b-16e-instruct",
    "meta-llama/llama-4-maverick-17b-128e-instruct",
})
