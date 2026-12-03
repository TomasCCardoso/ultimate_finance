"""Database models for companies, locations, news events and prices."""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow_naive() -> datetime:
    """UTC now without tzinfo, which is how SQLite stores timestamps."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[int] = mapped_column(primary_key=True)
    ticker: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(160))
    sector: Mapped[str] = mapped_column(String(120), default="")
    hq_lat: Mapped[float] = mapped_column(Float)
    hq_lon: Mapped[float] = mapped_column(Float)
    hq_country: Mapped[str] = mapped_column(String(80), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    keywords: Mapped[list[str]] = mapped_column(JSON, default=list)
    aliases: Mapped[list[str]] = mapped_column(JSON, default=list)
    is_tracked: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)

    locations: Mapped[list["Location"]] = relationship(
        back_populates="company",
        cascade="all, delete-orphan",
        order_by="Location.id",
    )
    events: Mapped[list["Event"]] = relationship(back_populates="company")
    news_sync_state: Mapped["NewsSyncState | None"] = relationship(
        back_populates="company",
        cascade="all, delete-orphan",
        uselist=False,
    )
    price_bars: Mapped[list["PriceBar"]] = relationship(
        back_populates="company",
        cascade="all, delete-orphan",
    )
    relations: Mapped[list["CompanyRelation"]] = relationship(
        back_populates="company",
        cascade="all, delete-orphan",
        foreign_keys="CompanyRelation.company_id",
    )


class Location(Base):
    __tablename__ = "locations"
    __table_args__ = (Index("ix_locations_company_kind", "company_id", "kind"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(160))
    kind: Mapped[str] = mapped_column(String(32))
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)
    country: Mapped[str] = mapped_column(String(80), default="")
    description: Mapped[str] = mapped_column(Text, default="")

    company: Mapped[Company] = relationship(back_populates="locations")


class CompanyRelation(Base):
    """Directed edge: ``related_ticker`` has ``relation_type`` relative to company."""

    __tablename__ = "company_relations"
    __table_args__ = (
        UniqueConstraint("company_id", "related_ticker", "relation_type", name="uq_relation_edge"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    related_ticker: Mapped[str] = mapped_column(String(16), index=True)
    relation_type: Mapped[str] = mapped_column(String(32))

    company: Mapped[Company] = relationship(back_populates="relations", foreign_keys=[company_id])


class Event(Base):
    __tablename__ = "events"
    __table_args__ = (
        Index("ix_events_company_published", "company_id", "published_at"),
        Index("ix_events_published", "published_at"),
        Index("ix_events_category_published", "category", "published_at"),
        Index("ix_events_relevance", "relevance"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int | None] = mapped_column(
        ForeignKey("companies.id", ondelete="SET NULL"), nullable=True, index=True
    )
    title: Mapped[str] = mapped_column(String(500))
    summary: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str] = mapped_column(String(1200), default="")
    source: Mapped[str] = mapped_column(String(200), default="")
    published_at: Mapped[datetime] = mapped_column(DateTime, index=True)
    lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    lon: Mapped[float | None] = mapped_column(Float, nullable=True)
    country: Mapped[str] = mapped_column(String(120), default="")
    sentiment_label: Mapped[str] = mapped_column(String(16), default="neutral")
    sentiment_score: Mapped[float] = mapped_column(Float, default=0.5)
    relevance: Mapped[float] = mapped_column(Float, default=0.0)
    relevance_explanation: Mapped[str] = mapped_column(Text, default="")
    category: Mapped[str] = mapped_column(String(40), default="outros")
    language: Mapped[str] = mapped_column(String(16), default="en")
    location_inferred: Mapped[bool] = mapped_column(Boolean, default=False)
    dedupe_key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow_naive)

    company: Mapped[Company | None] = relationship(back_populates="events")

    @property
    def company_ticker(self) -> str | None:
        return self.company.ticker if self.company else None


class PriceBar(Base):
    __tablename__ = "price_bars"
    __table_args__ = (
        UniqueConstraint("company_id", "date", name="uq_price_bar_company_date"),
        Index("ix_price_bars_company_date", "company_id", "date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    date: Mapped[date] = mapped_column(Date, index=True)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[int] = mapped_column(Integer, default=0)

    company: Mapped[Company] = relationship(back_populates="price_bars")


class NewsSyncState(Base):
    """Persisted GDELT sync state for one company.

    Keeping this outside the company row makes the state survive restarts and
    avoids a schema change on SQLite databases created by older versions.
    """

    __tablename__ = "news_sync_states"

    company_id: Mapped[int] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), primary_key=True
    )
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str] = mapped_column(String(240), default="")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow_naive, onupdate=utcnow_naive
    )

    company: Mapped[Company] = relationship(back_populates="news_sync_state")


class BenchmarkBar(Base):
    """Daily close for an index used by the market model (e.g. ^GSPC)."""

    __tablename__ = "benchmark_bars"
    __table_args__ = (
        UniqueConstraint("symbol", "date", name="uq_benchmark_symbol_date"),
        Index("ix_benchmark_symbol_date", "symbol", "date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(24), index=True)
    date: Mapped[date] = mapped_column(Date, index=True)
    close: Mapped[float] = mapped_column(Float)
