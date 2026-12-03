"""Finnhub company-news client (optional integration).

Create a free key at https://finnhub.io/register and put it in
``FINNHUB_API_KEY`` in backend/.env. Without a key this module simply returns
no articles; the rest of the app keeps working with GDELT.
"""

from __future__ import annotations

import logging
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any

import requests

from ..config import settings
from .articles import RawArticle

LOGGER = logging.getLogger(__name__)

FINNHUB_URL = "https://finnhub.io/api/v1/company-news"
_CACHE_TTL_SECONDS = 600.0
_MIN_INTERVAL_SECONDS = 1.1
_REQUEST_TIMEOUT = 20

_SESSION = requests.Session()
_SESSION.headers.update({"User-Agent": "globo-invest/1.0"})

_CACHE: dict[tuple[str, int], tuple[float, list[dict[str, Any]]]] = {}
_CACHE_LOCK = threading.Lock()
_REQUEST_LOCK = threading.Lock()
_FETCH_LOCK = threading.Lock()
_LAST_REQUEST_AT = 0.0


def is_configured() -> bool:
    """Whether a Finnhub token is available in the environment."""
    return bool(settings.finnhub_api_key.strip())


def _throttle() -> None:
    global _LAST_REQUEST_AT
    with _REQUEST_LOCK:
        elapsed = time.monotonic() - _LAST_REQUEST_AT
        wait_for = _MIN_INTERVAL_SECONDS - elapsed
        if wait_for > 0:
            time.sleep(wait_for)
        _LAST_REQUEST_AT = time.monotonic()


def _cache_lookup(cache_key: tuple[str, int]) -> list[dict[str, Any]] | None:
    with _CACHE_LOCK:
        cached = _CACHE.get(cache_key)
        if cached and (time.monotonic() - cached[0]) < _CACHE_TTL_SECONDS:
            return cached[1]
    return None


def _fetch(symbol: str, days_back: int) -> list[dict[str, Any]]:
    if not is_configured():
        return []
    cache_key = (symbol, days_back)
    cached = _cache_lookup(cache_key)
    if cached is not None:
        return cached

    with _FETCH_LOCK:
        cached = _cache_lookup(cache_key)
        if cached is not None:
            return cached

        today = date.today()
        params = {
            "symbol": symbol,
            "from": (today - timedelta(days=days_back)).isoformat(),
            "to": today.isoformat(),
            "token": settings.finnhub_api_key,
        }

        last_error: Exception | None = None
        for attempt in range(3):
            try:
                _throttle()
                response = _SESSION.get(FINNHUB_URL, params=params, timeout=_REQUEST_TIMEOUT)
                if response.status_code == 429:
                    LOGGER.warning("Finnhub rate limit hit; backing off")
                    time.sleep(4 * (attempt + 1))
                    continue
                if response.status_code >= 500:
                    time.sleep(2 * (attempt + 1))
                    continue
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, list):
                    LOGGER.warning("Unexpected Finnhub payload for %s", symbol)
                    return []
                with _CACHE_LOCK:
                    _CACHE[cache_key] = (time.monotonic(), payload)
                return payload
            except (requests.RequestException, ValueError) as exc:
                last_error = exc
                time.sleep(2 * (attempt + 1))

        # Do not log the exception text: the request URL contains the API token.
        LOGGER.warning(
            "Finnhub request failed for %s (%s)",
            symbol,
            type(last_error).__name__ if last_error else "unknown error",
        )
        return []


def fetch_company_articles(company: Any) -> list[RawArticle]:
    """Return recent Finnhub articles for a tracked company."""
    ticker = str(getattr(company, "ticker", "") or "").upper()
    if not ticker or not is_configured():
        return []

    articles: list[RawArticle] = []
    seen: set[str] = set()
    for item in _fetch(ticker, settings.finnhub_days_back):
        title = str(item.get("headline") or "").strip()
        url = str(item.get("url") or "").strip()
        if len(title) < 8:
            continue
        key = url or title.lower()
        if key in seen:
            continue
        seen.add(key)
        timestamp = item.get("datetime")
        try:
            published = datetime.fromtimestamp(int(timestamp), tz=timezone.utc).replace(tzinfo=None)
        except (TypeError, ValueError, OSError):
            published = datetime.now(timezone.utc).replace(tzinfo=None)
        articles.append(
            RawArticle(
                title=title,
                url=url,
                source=str(item.get("source") or "Finnhub"),
                published_at=published,
                summary=str(item.get("summary") or ""),
                language="en",
                country_hint=None,
                extra={"finnhub_id": str(item.get("id") or "")},
            )
        )
    LOGGER.info("Finnhub: %d articles for %s", len(articles), ticker)
    return articles
