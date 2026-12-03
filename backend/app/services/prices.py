"""Price data via yfinance, persisted incrementally in SQLite.

yfinance is a prototype-grade source: it can be rate-limited, delayed, or
temporarily unavailable. Every method therefore degrades to the last stored
bars and surfaces a readable error instead of crashing the API.
"""

from __future__ import annotations

import logging
import math
import threading
import time
from datetime import date, datetime, timedelta, timezone

import pandas as pd
import yfinance as yf
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import BenchmarkBar, Company, PriceBar

LOGGER = logging.getLogger(__name__)

RANGE_DAYS: dict[str, int] = {"1m": 31, "3m": 92, "6m": 183, "1y": 366}
DEFAULT_HISTORY_DAYS = 730
_QUOTE_CACHE_TTL = 60.0
_CACHE: dict[str, tuple[float, dict]] = {}
_CACHE_LOCK = threading.Lock()


class PriceDataError(RuntimeError):
    """Raised when a market-data download cannot be completed."""


def _finite(value: object) -> float | None:
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _download(ticker: str, start: date, end: date | None = None) -> pd.DataFrame:
    """Download daily bars with a small retry/backoff loop."""
    end_date = end or date.today()
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            frame = yf.Ticker(ticker).history(
                start=start.isoformat(),
                end=(end_date + timedelta(days=1)).isoformat(),
                interval="1d",
                auto_adjust=True,
                actions=False,
                raise_errors=False,
            )
            if frame is None or frame.empty:
                raise PriceDataError(f"Sem dados de mercado para {ticker}")
            return frame
        except Exception as exc:  # yfinance raises many different types
            last_error = exc
            time.sleep(1.5 * (attempt + 1))
    raise PriceDataError(str(last_error) if last_error else f"Falha ao obter {ticker}")


def refresh_company_prices(
    db: Session,
    company: Company,
    period_days: int = DEFAULT_HISTORY_DAYS,
) -> int:
    """Fetch only missing daily bars (plus a short overlap) and upsert them."""
    today = date.today()
    last_date = db.scalar(
        select(func.max(PriceBar.date)).where(PriceBar.company_id == company.id)
    )
    if last_date:
        start = last_date + timedelta(days=1)
        download_start = max(today - timedelta(days=period_days), last_date - timedelta(days=7))
    else:
        start = today - timedelta(days=period_days)
        download_start = start
    if start > today:
        return 0

    try:
        frame = _download(company.ticker, download_start, today)
    except PriceDataError:
        raise

    existing = {
        bar.date: bar
        for bar in db.scalars(
            select(PriceBar).where(
                PriceBar.company_id == company.id,
                PriceBar.date >= download_start,
            )
        ).all()
    }
    added = 0
    for index, row in frame.iterrows():
        try:
            bar_date = pd.Timestamp(index).date()
        except Exception:
            continue
        open_price = _finite(row.get("Open"))
        high = _finite(row.get("High"))
        low = _finite(row.get("Low"))
        close = _finite(row.get("Close"))
        if None in (open_price, high, low, close):
            continue
        volume_value = _finite(row.get("Volume")) or 0.0
        existing_bar = existing.get(bar_date)
        if existing_bar is None:
            db.add(
                PriceBar(
                    company_id=company.id,
                    date=bar_date,
                    open=open_price,
                    high=high,
                    low=low,
                    close=close,
                    volume=int(volume_value),
                )
            )
            added += 1
        else:
            existing_bar.open = open_price
            existing_bar.high = high
            existing_bar.low = low
            existing_bar.close = close
            existing_bar.volume = int(volume_value)
    db.commit()
    LOGGER.info("%s: %d new price bars", company.ticker, added)
    return added


def _load_bars(db: Session, company_id: int, start: date, limit: int | None = None) -> list[PriceBar]:
    stmt = (
        select(PriceBar)
        .where(PriceBar.company_id == company_id, PriceBar.date >= start)
        .order_by(PriceBar.date)
    )
    if limit:
        stmt = stmt.limit(limit)
    return list(db.scalars(stmt).all())


def get_history(
    db: Session,
    company: Company,
    range_name: str,
) -> tuple[list[PriceBar], str | None]:
    """Return bars for a UI range and an optional human-readable warning."""
    days = RANGE_DAYS.get(range_name, RANGE_DAYS["3m"])
    start = date.today() - timedelta(days=days)
    bars = _load_bars(db, company.id, start)
    last_date = bars[-1].date if bars else None
    stale = last_date is None or last_date < date.today() - timedelta(days=4)
    error: str | None = None
    if stale:
        try:
            refresh_company_prices(db, company)
        except PriceDataError as exc:
            LOGGER.warning("Price refresh failed for %s: %s", company.ticker, exc)
            error = str(exc)
        bars = _load_bars(db, company.id, start)
    return bars, error


def _quote_from_database(
    db: Session, company: Company
) -> dict:
    bars = list(
        db.scalars(
            select(PriceBar)
            .where(PriceBar.company_id == company.id)
            .order_by(PriceBar.date.desc())
            .limit(2)
        ).all()
    )
    if not bars:
        return {
            "ticker": company.ticker,
            "price": None,
            "previous_close": None,
            "change": None,
            "change_percent": None,
            "as_of": None,
            "currency": "USD",
            "delayed": True,
            "source": "yfinance",
            "error": "Sem dados de preço guardados. Tenta novamente dentro de instantes.",
        }
    latest = bars[0]
    previous = bars[1] if len(bars) > 1 else None
    price = float(latest.close)
    previous_close = float(previous.close) if previous else None
    change = price - previous_close if previous_close is not None else None
    change_percent = (change / previous_close * 100) if change is not None and previous_close else None
    return {
        "ticker": company.ticker,
        "price": price,
        "previous_close": previous_close,
        "change": change,
        "change_percent": change_percent,
        "as_of": latest.date.isoformat(),
        "currency": "USD",
        "delayed": True,
        "source": "yfinance (último fecho guardado)",
        "error": None,
    }


def get_latest_quote(db: Session, company: Company) -> dict:
    """Return a near-real-time quote, falling back to the latest daily close."""
    ticker = company.ticker.upper()
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _CACHE.get(ticker)
        if cached and now - cached[0] < _QUOTE_CACHE_TTL:
            return dict(cached[1])

    result: dict | None = None
    try:
        fast = yf.Ticker(ticker).fast_info
        price = _finite(getattr(fast, "last_price", None))
        previous_close = _finite(getattr(fast, "previous_close", None))
        currency = str(getattr(fast, "currency", None) or "USD")
        if price is None:
            raise PriceDataError("last_price indisponível")
        change = price - previous_close if previous_close is not None else None
        change_percent = (
            change / previous_close * 100 if change is not None and previous_close else None
        )
        result = {
            "ticker": ticker,
            "price": price,
            "previous_close": previous_close,
            "change": change,
            "change_percent": change_percent,
            "as_of": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "currency": currency,
            "delayed": True,
            "source": "yfinance (cotação com atraso)",
            "error": None,
        }
    except Exception as exc:
        LOGGER.info("Live quote failed for %s (%s); using stored close", ticker, exc)
        try:
            bars = _load_bars(db, company.id, date.today() - timedelta(days=10))
            if not bars or bars[-1].date < date.today() - timedelta(days=4):
                refresh_company_prices(db, company)
        except Exception:
            pass
        result = _quote_from_database(db, company)

    with _CACHE_LOCK:
        _CACHE[ticker] = (time.monotonic(), result)
    return dict(result)


def get_benchmark_bars(
    db: Session,
    symbol: str,
    start: date,
    end: date | None = None,
) -> list[BenchmarkBar]:
    """Return benchmark daily closes, downloading/caching them when needed."""
    end_date = end or date.today()
    bars = list(
        db.scalars(
            select(BenchmarkBar)
            .where(BenchmarkBar.symbol == symbol, BenchmarkBar.date >= start)
            .order_by(BenchmarkBar.date)
        ).all()
    )
    covers_start = bool(bars) and bars[0].date <= start + timedelta(days=7)
    covers_end = bool(bars) and bars[-1].date >= end_date - timedelta(days=7)
    if bars and covers_start and covers_end:
        return bars

    try:
        frame = _download(symbol, start, end_date)
    except PriceDataError as exc:
        if bars:
            LOGGER.warning("Benchmark refresh failed, using cached data: %s", exc)
            return bars
        raise

    existing = {
        bar.date: bar
        for bar in db.scalars(
            select(BenchmarkBar).where(
                BenchmarkBar.symbol == symbol,
                BenchmarkBar.date >= start,
            )
        ).all()
    }
    for index, row in frame.iterrows():
        try:
            bar_date = pd.Timestamp(index).date()
        except Exception:
            continue
        close = _finite(row.get("Close"))
        if close is None:
            continue
        bar = existing.get(bar_date)
        if bar is None:
            db.add(BenchmarkBar(symbol=symbol, date=bar_date, close=close))
        else:
            bar.close = close
    db.commit()
    return list(
        db.scalars(
            select(BenchmarkBar)
            .where(BenchmarkBar.symbol == symbol, BenchmarkBar.date >= start)
            .order_by(BenchmarkBar.date)
        ).all()
    )
