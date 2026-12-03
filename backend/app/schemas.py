"""Pydantic schemas shared by the API routers and the frontend contract."""

from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

LocationKind = Literal[
    "headquarters",
    "fab",
    "supplier",
    "assembly",
    "market",
    "datacenter",
]

CategoryName = Literal[
    "geopolitica",
    "resultados",
    "regulacao",
    "cadeia_abastecimento",
    "tecnologia",
    "macro",
    "outros",
]

SentimentLabel = Literal["positive", "negative", "neutral"]
RangeName = Literal["1m", "3m", "6m", "1y"]


class LocationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    kind: LocationKind
    lat: float
    lon: float
    country: str
    description: str


class CompanyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ticker: str
    name: str
    sector: str
    hq_lat: float
    hq_lon: float
    hq_country: str
    description: str


class CompanyDetail(CompanyOut):
    locations: list[LocationOut] = Field(default_factory=list)


class LocationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    kind: LocationKind
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    country: str = Field(default="", max_length=80)
    description: str = Field(default="", max_length=1000)


class CompanyCreate(BaseModel):
    """Add a company explicitly or pull its metadata from companies.json catalog."""

    ticker: str = Field(min_length=1, max_length=16, pattern=r"^[A-Za-z0-9.\-^]+$")
    name: str | None = Field(default=None, max_length=160)
    sector: str | None = Field(default=None, max_length=120)
    hq_lat: float | None = Field(default=None, ge=-90, le=90)
    hq_lon: float | None = Field(default=None, ge=-180, le=180)
    hq_country: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=2000)
    locations: list[LocationCreate] = Field(default_factory=list)
    use_catalog: bool = True

    @field_validator("ticker")
    @classmethod
    def _upper_ticker(cls, value: str) -> str:
        return value.strip().upper()


class EventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    company_id: int | None
    company_ticker: str | None = None
    title: str
    summary: str
    url: str
    source: str
    published_at: datetime
    lat: float | None
    lon: float | None
    country: str
    sentiment_label: SentimentLabel
    sentiment_score: float
    relevance: float
    relevance_explanation: str
    category: CategoryName
    language: str
    location_inferred: bool
    created_at: datetime


class FeedStatusOut(BaseModel):
    """Freshness of the news feed and why it may be showing cached data."""

    ticker: str | None = None
    state: Literal["ok", "stale", "rate_limited", "error", "unknown"]
    stale: bool = False
    last_success_at: datetime | None = None
    cooldown_until: datetime | None = None
    consecutive_failures: int = 0
    message: str | None = None


class EventListOut(BaseModel):
    items: list[EventOut]
    count: int
    server_time: datetime
    feed: FeedStatusOut | None = None


class PriceBarOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    date: date
    open: float
    high: float
    low: float
    close: float
    volume: int


class PriceHistoryOut(BaseModel):
    ticker: str
    range: RangeName
    bars: list[PriceBarOut]
    delayed: bool = True
    source: str = "yfinance"
    error: str | None = None


class LatestPriceOut(BaseModel):
    ticker: str
    price: float | None = None
    previous_close: float | None = None
    change: float | None = None
    change_percent: float | None = None
    as_of: str | None = None
    currency: str = "USD"
    delayed: bool = True
    source: str = ""
    error: str | None = None


class WindowSentimentOut(BaseModel):
    window: str
    avg_score: float | None = None
    label: SentimentLabel = "neutral"
    count: int = 0


class SentimentResponse(BaseModel):
    ticker: str
    windows: list[WindowSentimentOut]


class RelatedCompanyOut(BaseModel):
    ticker: str
    name: str
    sector: str
    hq_country: str
    relation_type: str
    relation_label: str
    common_locations: list[str] = Field(default_factory=list)
    correlation_12m: float | None = None
    tracked: bool = False
    reason: str = ""


class RelatedResponse(BaseModel):
    ticker: str
    items: list[RelatedCompanyOut]


class SuggestionOut(RelatedCompanyOut):
    score: float = 0.0


class SuggestionsResponse(BaseModel):
    ticker: str
    items: list[SuggestionOut]


class WindowImpactOut(BaseModel):
    window: str
    n: int
    mean_car: float | None = None
    median_car: float | None = None
    t_stat: float | None = None
    significant: bool = False


class CategoryImpactOut(BaseModel):
    category: str
    label: str
    n_events: int
    windows: list[WindowImpactOut]


class ImpactResponse(BaseModel):
    ticker: str
    benchmark: str
    estimation_window: str
    event_windows: list[str]
    generated_at: datetime
    results: list[CategoryImpactOut]
    message: str | None = None
    limitations: list[str] = Field(default_factory=list)
