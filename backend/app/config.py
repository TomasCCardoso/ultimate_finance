"""Application configuration loaded from environment variables.

Values are intentionally conservative: the app must boot without any API key
or heavy ML package. Optional integrations degrade gracefully at runtime.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# config.py -> app -> backend -> project root
PROJECT_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = PROJECT_ROOT / "backend"
FRONTEND_DIR_DEFAULT = PROJECT_ROOT / "frontend"


class Settings(BaseSettings):
    """Runtime settings read from the environment and backend/.env."""

    model_config = SettingsConfigDict(
        env_file=(PROJECT_ROOT / ".env", BACKEND_DIR / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "Globo 3D de Notícias e Investimentos"
    api_prefix: str = "/api"
    database_url: str = "sqlite:///./globo_invest.db"

    finnhub_api_key: str = ""
    gdelt_timespan: str = "7d"
    gdelt_max_records: int = Field(default=100, ge=1, le=250)
    gdelt_min_interval_seconds: float = Field(default=5.5, ge=1.0)
    finnhub_days_back: int = Field(default=7, ge=1, le=365)

    enable_scheduler: bool = True
    news_refresh_minutes: int = Field(default=15, ge=5)
    prices_refresh_minutes: int = Field(default=60, ge=5)

    sentiment_backend: Literal["auto", "finbert", "lexicon"] = "auto"
    finbert_model: str = "ProsusAI/finbert"

    relevance_weight_mention: float = Field(default=0.40, ge=0.0, le=1.0)
    relevance_weight_location: float = Field(default=0.25, ge=0.0, le=1.0)
    relevance_weight_category: float = Field(default=0.20, ge=0.0, le=1.0)
    relevance_weight_freshness: float = Field(default=0.15, ge=0.0, le=1.0)

    benchmark_ticker: str = "^GSPC"
    cors_origins: str = (
        "http://127.0.0.1:8000,http://localhost:8000,"
        "http://127.0.0.1:5500,http://localhost:5500"
    )
    frontend_dir: Path = FRONTEND_DIR_DEFAULT

    @field_validator("cors_origins")
    @classmethod
    def _strip_origins(cls, value: str) -> str:
        return ",".join(origin.strip() for origin in value.split(",") if origin.strip())

    @property
    def cors_origin_list(self) -> list[str]:
        """CORS origins as a list, ready for FastAPI's middleware."""
        return [origin for origin in self.cors_origins.split(",") if origin]

    @property
    def relevance_weights(self) -> dict[str, float]:
        """Weights used by the relevance score, normalised to sum to 1."""
        raw = {
            "mention": self.relevance_weight_mention,
            "location": self.relevance_weight_location,
            "category": self.relevance_weight_category,
            "freshness": self.relevance_weight_freshness,
        }
        total = sum(raw.values())
        if total <= 0:
            return {"mention": 0.25, "location": 0.25, "category": 0.25, "freshness": 0.25}
        return {key: value / total for key, value in raw.items()}


@lru_cache
def get_settings() -> Settings:
    """Return the cached settings singleton."""
    return Settings()


settings = get_settings()
