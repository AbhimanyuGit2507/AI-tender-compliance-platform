"""
BidKaro — Application Configuration
All config loaded from environment variables via Pydantic Settings v2.
Never import this at module level outside app startup; always use get_settings().
"""
from functools import lru_cache
from typing import Literal
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_DEV_SECRET_KEY = "bidkaro-dev-secret-key-32-chars-long-minimum!"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "backend/.env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ── Application ───────────────────────────────────────────────────
    app_env: Literal["development", "staging", "production"] = "development"
    app_secret_key: str = Field(default=DEFAULT_DEV_SECRET_KEY, min_length=32)
    app_host: str = "0.0.0.0"
    app_port: int = 8000
    app_debug: bool = False

    # ── Database ──────────────────────────────────────────────────────
    database_url: str = Field(
        default="postgresql+asyncpg://bidkaro:bidkaro@localhost:5432/bidkaro"
    )
    database_url_sync: str = Field(
        default="postgresql+psycopg2://bidkaro:bidkaro@localhost:5432/bidkaro"
    )
    db_pool_size: int = 10
    db_max_overflow: int = 20

    # ── Redis / Celery ────────────────────────────────────────────────
    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/0"
    celery_result_backend: str = "redis://localhost:6379/1"
    # Send ingestion to Celery only when a worker is actually deployed. Redis being reachable is not enough:
    # without a worker, jobs would sit in the queue forever.
    use_celery_worker: bool = False

    # ── Durable job queue (Postgres `jobs` table, in-process workers) ─
    # Concurrent worker loops started in the FastAPI lifespan. 0 disables the in-process workers.
    job_worker_concurrency: int = 2
    # Document ingestions running at once per instance (two PDFs at once ran a 512 MB instance out of memory).
    ingest_concurrency: int = 1
    job_poll_interval_seconds: float = 2.0
    # Retry delay = job_backoff_base_seconds * 2 ** (attempt - 1)
    job_backoff_base_seconds: float = 30.0
    # Daily scheduler (runs inside the job workers): "HH:MM" India time. Each day's run is one job with a
    # dated dedupe key, so several instances never double-send. SCHEDULER_ENABLED=false turns it off.
    scheduler_enabled: bool = True
    digest_hour_ist: str = "07:30"
    reminder_hour_ist: str = "08:00"
    lifecycle_hour_ist: str = "10:30"  # inside the hours for tips and offers (messages/control.py)
    weekly_summary_hour_ist: str = "08:15"  # Mondays
    low_credit_threshold: int = 25
    # Base URL used in email links (saved-search digest, reminders).
    public_app_url: str = "https://bidbharo.com"

    # ── Feature gates & cost caps ─────────────────────────────────────
    # Experimental AI routes (/api/advanced/*: swarm review, Monte Carlo price-to-win, mock committee,
    # voice briefing, precedence graph) answer 410 feature_unavailable unless this is true.
    enable_experimental_ai: bool = False
    # Company-document reads (free) allowed per tenant per IST day.
    company_doc_reads_per_day: int = 30

    # ── Object Storage ────────────────────────────────────────────────
    storage_backend: Literal["local", "db", "r2", "s3"] = "local"
    storage_local_path: str = "./uploads"
    r2_account_id: str = ""
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket_name: str = "bidkaro-documents"
    r2_public_url: str = ""

    # ── LLM Architecture Mode (Option A: Unified OpenRouter Hub) ─────
    llm_provider: Literal["openrouter", "multi_direct", "ollama"] = "multi_direct"

    # ── OpenRouter Unified Provider (Tiers 1, 2 & 3 via 1 wallet) ────
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model_fast_text: str = "google/gemini-3.5-flash-lite"  # Tier 1: extraction & RAG
    openrouter_model_ocr: str = "google/gemini-3.5-flash-lite"        # Tier 2: scanned pages and tables
    openrouter_model_reasoning: str = "google/gemini-3.6-flash"       # Tier 3: methodology & bid synthesis
    openrouter_model_audit: str = "google/gemini-3.6-flash"           # Tier 3: pre-flight submission audit

    # ── Direct Multi-Provider Keys (Option B / Fallbacks) ────────────
    model_fast_text: str = "openai/gpt-oss-120b"  # Groq self-serve; see app/core/retired_models.py
    groq_api_key: str = ""
    groq_base_url: str = "https://api.groq.com/openai/v1"
    # Groq model tried when the primary Groq model is rejected (HTTP 400/404).
    model_fallback_groq: str = "qwen/qwen3.8-27b"

    # Groq model used when the two above have no room left this minute or today (each model has its own limit).
    model_overflow_groq: str = "openai/gpt-oss-20b"

    model_multimodal_ocr: str = "gemini-3.5-flash-lite"
    model_ocr_groq: str = "qwen/qwen3.8-27b"  # Groq vision: reads scanned (incl. Hindi) pages with the key prod already has
    ocr_max_pages: int = 80                    # per document; pages beyond it are listed as unread (cost cap, about Rs 0.30 a page)
    # Reads scanned pages in Indian languages (paid, about Rs 0.59 a page). Empty: this server reads them with Tesseract.
    sarvam_api_key: str = ""
    sarvam_page_cost_inr: float = 0.59
    sarvam_max_pages: int = 30            # a longer scan is read on this server
    sarvam_timeout_seconds: float = 300.0
    language_local_pages: int = 40        # read on this server per file; the AI for ordinary scans takes the rest
    gemini_api_key: str = ""
    # Direct-Gemini model used when every reasoning provider before it failed.
    model_fallback_gemini: str = "gemini-3.5-flash-lite"

    model_reasoning: str = "openai/gpt-oss-120b"
    model_reasoning_provider: Literal["groq", "gemini", "openrouter", "ollama"] = "openrouter"

    # Ask: a second, small AI call reads each answer against the text it cites. Off or too slow: more answers say "compare".
    ask_second_reader: bool = True
    ask_second_reader_timeout_seconds: float = 8.0
    # Eligibility: after a paid check, a small AI call explains the clause words our rules could not place. It decides nothing.
    eligibility_clause_reader: bool = True
    eligibility_clause_reader_timeout_seconds: float = 8.0

    # ── Local / Free LLM Options (Ollama) ───────────────────────────
    ollama_base_url: str = "http://localhost:11434/v1"
    ollama_model: str = "llama3.1:8b"

    # ── Embeddings & Cross-Encoder Reranker (10/10 RAG) ──────────────
    embedding_provider: Literal["fastembed", "gemini", "openai"] = "fastembed"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    openai_api_key: str = ""

    reranker_enabled: bool = True
    reranker_model: str = "ms-marco-TinyBERT-L-2-v2"
    reranker_top_k: int = 6

    # ── Token / Cost Budget Controls & Dynamic Cost Governor ──────────
    max_extraction_tokens: int = 32_000
    usd_to_inr: float = 90.0  # AI prices are in USD; rates per model are in core/model_rates.py
    # Per-tender dynamic routing thresholds (full flagship quality below soft cap; economy mode between soft & hard;
    # non-critical overflow throttled at hard cap so every credit pack stays profitable).
    tender_soft_budget_inr: float = 18.0
    tender_hard_budget_inr: float = 40.0
    ocr_economy_after_page: int = 12
    cost_governor_enabled: bool = True

    @model_validator(mode="after")
    def _require_brevo_key_in_production(self) -> "Settings":
        if self.app_env == "production" and not self.email_enabled:
            raise ValueError("BREVO_API_KEY is required in production")
        return self

    @model_validator(mode="after")
    def _refuse_retired_models_in_production(self) -> "Settings":
        from app.core.retired_models import RETIRED_MODELS

        if self.app_env == "production":
            for name in ("model_fast_text", "model_reasoning", "model_multimodal_ocr",
                         "model_fallback_groq", "model_fallback_gemini"):
                if getattr(self, name) in RETIRED_MODELS:
                    raise ValueError(f"{name.upper()}={getattr(self, name)!r} is a retired model id")
        return self

    # ── Credit System ─────────────────────────────────────────────────
    free_trial_credits: int = 25
    reconcile_hour_ist: str = "02:30"  # nightly wallet-vs-ledger check (HH:MM, IST), see services/ledger_reconcile.py
    credits_per_tender: int = 100
    anon_max_cost_inr: float = 0.15

    # ── Razorpay Payment Gateway ──────────────────────────────────────
    razorpay_key_id: str = ""
    razorpay_key_secret: str = ""
    razorpay_webhook_secret: str = ""
    allow_demo_checkout: bool = False

    # ── Live Tender Listings Feed (India Tenders Register API) ───────
    itr_api_key: str = ""
    itr_base_url: str = "https://indiatendersregister.com/api/v1"
    itr_cache_ttl_seconds: int = 900            # searches
    itr_detail_cache_ttl_seconds: int = 3600    # tender detail (already lists its documents)
    itr_tenant_daily_calls: int = 60            # billed (uncached) browse calls per tenant per IST day
    itr_free_tenant_daily_calls: int = 15       # same, for tenants that have never bought credits (Rs 7.50/day)
    itr_global_daily_calls: int = 600           # all tenants + digests; Rs 0.50 each, so Rs 300/day at most
    itr_public_daily_calls: int = 80            # dedicated cap for anonymous /explore browsing (Rs 40/day at most)
    itr_public_cache_ttl_seconds: int = 1800    # 30-min cache for public searches
    itr_intel_daily_calls: int = 40             # dedicated cap for L1/AOC awards intel (Rs 20/day at most)
    itr_intel_cache_ttl_seconds: int = 86400    # 24-hour Postgres cache for market intel
    itr_min_wallet_inr: float = 5.0             # stop spending below this wallet balance
    itr_max_import_docs: int = 6
    itr_detail_db_ttl_seconds: int = 43200      # tender detail cached in Postgres, shared by all tenants

    # ── Google OAuth2 SSO ─────────────────────────────────────────────
    google_client_id: str = ""
    google_client_secret: str = ""
    # Development only: accept Google tokens without checking which site they were issued to.
    allow_unverified_google_audience: bool = False

    # ── Rate Limiting & Usage Shield ──────────────────────────────────
    rate_limit_per_minute: int = 120
    auth_rate_limit_per_minute: int = 20
    # Number of reverse proxies in front of the app that append to X-Forwarded-For (Render: 1)
    trusted_proxy_hops: int = 1
    trial_rate_limit_per_day: int = 1

    # ── Email Service (Brevo / Sendinblue Transactional & Opt-In) ─────
    brevo_api_key: str = ""
    brevo_sender_email: str = "alerts@mail.bidbharo.com"
    brevo_sender_name: str = "BidBharo"
    brevo_reply_to: str = "support@bidbharo.com"
    brevo_list_id: int | None = None
    frontend_url: str = "http://localhost:5173"
    otp_expire_seconds: int = 300  # 5 minutes

    # ── WhatsApp Business Adapter (pluggable; dry-run while disabled) ─
    whatsapp_provider: Literal["disabled", "meta_cloud", "interakt", "wati"] = "disabled"
    whatsapp_api_key: str = ""
    whatsapp_access_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_webhook_verify_token: str = ""
    whatsapp_app_secret: str = ""      # Meta app secret: signs every webhook call (X-Hub-Signature-256)
    whatsapp_webhook_secret: str = ""  # Interakt / Wati: our secret in the webhook URL (?token=) or X-Webhook-Secret
    whatsapp_template_namespace: str = ""
    whatsapp_base_url: str = ""

    # ── Admin Authorization ───────────────────────────────────────────
    admin_emails: str = ""

    # ── Seller GST Invoice Switch (off until GST registration active) ─
    seller_gst_enabled: bool = False
    seller_gstin: str = ""
    seller_legal_name: str = "BidBharo"
    seller_address: str = ""
    seller_sac_code: str = "998313"

    # ── CORS ──────────────────────────────────────────────────────────
    cors_origins: str = "http://localhost:5173,http://localhost:3000"
    # Preview deployments allowed besides the list above. Default: this project's own Vercel previews only.
    cors_origin_regex: str = r"https://(bidbharo|bidkaro)(-[a-z0-9-]+-bidd3)?\.vercel\.app"

    @field_validator("cors_origins", mode="before")
    @classmethod
    def parse_cors(cls, v: str) -> str:
        return v  # kept as str; split at usage

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"

    @property
    def email_enabled(self) -> bool:
        return bool((self.brevo_api_key or "").strip())

    @model_validator(mode="after")
    def _no_container_disk_in_production(self) -> "Settings":
        # The container's disk is wiped on every restart: uploaded and cached tender files go to Postgres instead.
        if self.app_env == "production" and self.storage_backend == "local":
            self.storage_backend = "db"
        return self

    @model_validator(mode="after")
    def _refuse_default_secret_in_production(self) -> "Settings":
        if self.app_env == "production" and self.app_secret_key == DEFAULT_DEV_SECRET_KEY:
            raise ValueError("APP_SECRET_KEY must be set to a non-default value when APP_ENV=production")
        return self


@lru_cache
def get_settings() -> Settings:
    """Cached settings singleton. Use via Depends(get_settings) in routes."""
    return Settings()
