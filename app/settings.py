import os
import subprocess
from typing import Literal
from dotenv import load_dotenv
from pydantic import BaseModel, Field, model_validator


def _detect_version() -> str:
    env_ver = os.getenv("APP_VERSION", "").strip()
    if env_ver:
        return env_ver
    try:
        res = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            timeout=2,
            check=True,
        )
        return res.stdout.strip() or "dev"
    except Exception:
        return "dev"


class Settings(BaseModel):
    llm_provider: Literal["mock", "recorded", "gemini", "openai_compat"] = "mock"
    llm_model: str = Field(default="gemini-3.5-flash-lite", min_length=1)
    llm_api_key: str = ""
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    llm_timeout_s: float = Field(default=15.0, gt=0)
    connect_timeout_s: float = Field(default=3.0, gt=0)
    total_deadline_s: float = Field(default=25.0, gt=0)
    max_retries: int = Field(default=3, ge=1, le=5)
    max_concurrency: int = Field(default=5, ge=1)
    rate_limit_per_min: int = Field(default=20, ge=1)
    breaker_threshold: int = Field(default=5, ge=1)
    breaker_cooldown_s: float = Field(default=15.0, gt=0)
    cache_ttl_s: int = Field(default=300, ge=0)
    ai_enabled: bool = True
    fallback_enabled: bool = False
    trust_proxy: bool = False
    trust_proxy_hops: int = Field(default=1, ge=1, le=5)
    telegram_bot_token: str = ""
    run_bot_with_api: bool = False
    live_facts_enabled: bool = True
    news_live_enabled: bool = True
    embeddings_enabled: bool = True
    intent_router_enabled: bool = True
    embedding_model: str = Field(default="gemini-embedding-001", min_length=1)
    embedding_dimensions: int = Field(default=256, ge=64, le=3072)
    mock_delay_ms: int = Field(default=0, ge=0)
    mock_failure_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    mock_failure_kind: Literal[
        "timeout", "rate_limit", "unavailable", "invalid_json", "mid_stream", "auth", "bad_request"
    ] = "unavailable"
    record_mode: Literal["replay", "record", "passthrough"] = "replay"
    recordings_dir: str = "tests/recordings/coach"
    budget_daily_usd: float = Field(default=1.0, gt=0)
    db_path: str = Field(default="data/coach.db", min_length=1)
    log_file: str = Field(default="logs/app.log", min_length=1)
    app_version: str = "dev"

    @model_validator(mode="after")
    def check_provider_key(self) -> "Settings":
        if self.llm_provider in ("gemini", "openai_compat") and not self.llm_api_key.strip():
            raise ValueError(
                f"LLM_API_KEY is required when LLM_PROVIDER='{self.llm_provider}'"
            )
        return self


def load_settings() -> Settings:
    load_dotenv(override=False)
    return Settings(
        llm_provider=os.getenv("LLM_PROVIDER", "mock").strip().lower(),
        llm_model=os.getenv("LLM_MODEL", "gemini-3.5-flash-lite").strip(),
        llm_api_key=os.getenv("LLM_API_KEY", "").strip(),
        llm_base_url=os.getenv(
            "LLM_BASE_URL",
            "https://generativelanguage.googleapis.com/v1beta/openai/",
        ).strip(),
        llm_timeout_s=float(os.getenv("LLM_TIMEOUT_S", "15.0")),
        connect_timeout_s=float(os.getenv("CONNECT_TIMEOUT_S", "3.0")),
        total_deadline_s=float(os.getenv("TOTAL_DEADLINE_S", "25.0")),
        max_retries=int(os.getenv("MAX_RETRIES", "3")),
        max_concurrency=int(os.getenv("MAX_CONCURRENCY", "5")),
        rate_limit_per_min=int(os.getenv("RATE_LIMIT_PER_MIN", "20")),
        breaker_threshold=int(os.getenv("BREAKER_THRESHOLD", "5")),
        breaker_cooldown_s=float(os.getenv("BREAKER_COOLDOWN_S", "15.0")),
        cache_ttl_s=int(os.getenv("CACHE_TTL_S", "300")),
        ai_enabled=os.getenv("AI_ENABLED", "1").strip() not in ("0", "false", "no"),
        fallback_enabled=os.getenv("FALLBACK_ENABLED", "0").strip() in ("1", "true", "yes"),
        trust_proxy=os.getenv("TRUST_PROXY", "0").strip() in ("1", "true", "yes"),
        trust_proxy_hops=int(os.getenv("TRUST_PROXY_HOPS", "1")),
        telegram_bot_token=os.getenv("TELEGRAM_BOT_TOKEN", "").strip(),
        run_bot_with_api=os.getenv("RUN_BOT_WITH_API", "0").strip() in ("1", "true", "yes"),
        live_facts_enabled=os.getenv("LIVE_FACTS_ENABLED", "1").strip() not in ("0", "false", "no"),
        news_live_enabled=os.getenv("NEWS_LIVE_ENABLED", "1").strip() not in ("0", "false", "no"),
        embeddings_enabled=os.getenv("EMBEDDINGS_ENABLED", "1").strip() not in ("0", "false", "no"),
        intent_router_enabled=os.getenv("INTENT_ROUTER_ENABLED", "1").strip() not in ("0", "false", "no"),
        embedding_model=os.getenv("EMBEDDING_MODEL", "gemini-embedding-001").strip(),
        embedding_dimensions=int(os.getenv("EMBEDDING_DIMENSIONS", "256")),
        mock_delay_ms=int(os.getenv("MOCK_DELAY_MS", "0")),
        mock_failure_rate=float(os.getenv("MOCK_FAILURE_RATE", "0.0")),
        mock_failure_kind=os.getenv("MOCK_FAILURE_KIND", "unavailable").strip().lower(),
        record_mode=os.getenv("RECORD_MODE", "replay").strip().lower(),
        recordings_dir=os.getenv("RECORDINGS_DIR", "tests/recordings/coach").strip(),
        budget_daily_usd=float(os.getenv("BUDGET_DAILY_USD", "1.0")),
        db_path=os.getenv("DB_PATH", "data/coach.db").strip(),
        log_file=os.getenv("LOG_FILE", "logs/app.log").strip(),
        app_version=_detect_version(),
    )
