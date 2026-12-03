"""GDELT DOC 2.0 client.

GDELT is free and geolocates some media coverage, but the article-list API used
here returns only the publication's source country. The heavy lifting for
coordinates therefore lives in ``geocoding.py``. Requests are throttled to one
every few seconds, cached briefly and serialised end-to-end so that a scheduled
refresh cannot overlap a manual refresh and trigger HTTP 429 responses. A 429
opens a cooldown (honouring ``Retry-After`` when present) so later companies in
the same refresh do not hammer the same limit.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import requests

from ..config import settings
from .articles import RawArticle

LOGGER = logging.getLogger(__name__)

GDELT_URL = "https://api.gdeltproject.org/api/v2/doc/doc"
_CACHE_TTL_SECONDS = 600.0
_REQUEST_TIMEOUT = 30

_SESSION = requests.Session()
_SESSION.headers.update(
    {
        "User-Agent": "globo-invest/1.0 (educational project)",
        "Accept": "application/json",
    }
)

_CACHE: dict[tuple[str, str, int], tuple[float, list[dict[str, Any]]]] = {}
_CACHE_LOCK = threading.Lock()

# The throttle lock spaces out request starts. The fetch lock is deliberately
# held for the whole HTTP exchange (including retries), so two ingestion jobs
# can never have GDELT requests in flight at the same time.
_REQUEST_LOCK = threading.Lock()
_FETCH_LOCK = threading.Lock()
_LAST_REQUEST_AT = 0.0
_COOLDOWN_UNTIL = 0.0
_RATE_LIMIT_MIN_COOLDOWN = 20.0
_RATE_LIMIT_DEFAULT_COOLDOWN = 60.0
_RATE_LIMIT_MAX_COOLDOWN = 900.0


@dataclass(frozen=True)
class FetchStatus:
    """Why a GDELT call returned no articles, if it was not a normal empty feed."""

    rate_limited: bool = False
    error: str | None = None
    cooldown_until: datetime | None = None


def _throttle() -> None:
    """Serialise request starts so consecutive calls respect the interval."""
    global _LAST_REQUEST_AT
    with _REQUEST_LOCK:
        elapsed = time.monotonic() - _LAST_REQUEST_AT
        wait_for = settings.gdelt_min_interval_seconds - elapsed
        if wait_for > 0:
            time.sleep(wait_for)
        _LAST_REQUEST_AT = time.monotonic()


def _cooldown_until_datetime() -> datetime | None:
    """Expose the in-memory monotonic cooldown as a naive UTC timestamp."""
    remaining = _COOLDOWN_UNTIL - time.monotonic()
    if remaining <= 0:
        return None
    return (datetime.now(timezone.utc) + timedelta(seconds=remaining)).replace(
        tzinfo=None
    )


def _rate_limit_delay(response: Any) -> float:
    """Choose a safe cooldown after 429, honouring a numeric Retry-After."""
    headers = getattr(response, "headers", None) or {}
    raw = headers.get("Retry-After") if hasattr(headers, "get") else None
    try:
        requested = float(raw)
    except (TypeError, ValueError):
        requested = _RATE_LIMIT_DEFAULT_COOLDOWN
    return min(max(requested, _RATE_LIMIT_MIN_COOLDOWN), _RATE_LIMIT_MAX_COOLDOWN)


def build_query(company: Any) -> str:
    """Build a company-specific GDELT query from its curated keywords."""
    terms = [str(term).strip() for term in (getattr(company, "keywords", None) or []) if term]
    if not terms:
        terms = [getattr(company, "name", ""), getattr(company, "ticker", "")]
    cleaned: list[str] = []
    for term in terms[:10]:
        # Quotes are GDELT syntax; strip them from user/company labels so a
        # malformed term cannot break the whole query.
        safe_term = term.replace('"', " ").strip()
        if not safe_term:
            continue
        cleaned.append(f'"{safe_term}"' if " " in safe_term else safe_term)
    if not cleaned:
        fallback = str(getattr(company, "ticker", "") or "").strip()
        cleaned = [fallback] if fallback else []
    return "(" + " OR ".join(cleaned) + ")"


def _parse_seendate(raw: str | None) -> datetime:
    if raw:
        for fmt in ("%Y%m%dT%H%M%SZ", "%Y%m%dT%H%M%S"):
            try:
                return datetime.strptime(raw, fmt)
            except ValueError:
                continue
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _cache_lookup(cache_key: tuple[str, str, int]) -> list[dict[str, Any]] | None:
    with _CACHE_LOCK:
        cached = _CACHE.get(cache_key)
        if cached and (time.monotonic() - cached[0]) < _CACHE_TTL_SECONDS:
            return cached[1]
    return None


def _fetch_articles_locked(
    query: str,
    span: str,
    records: int,
    cache_key: tuple[str, str, int],
) -> tuple[list[dict[str, Any]], FetchStatus]:
    """Network exchange executed while ``_FETCH_LOCK`` is held."""
    global _COOLDOWN_UNTIL
    cached = _cache_lookup(cache_key)
    if cached is not None:
        return cached, FetchStatus()

    remaining = _COOLDOWN_UNTIL - time.monotonic()
    if remaining > 0:
        LOGGER.info("GDELT cooling down; skipping request for %.0fs", remaining)
        return [], FetchStatus(
            rate_limited=True, cooldown_until=_cooldown_until_datetime()
        )

    params = {
        "query": query,
        "mode": "artlist",
        "format": "json",
        "maxrecords": records,
        "timespan": span,
        "sort": "datedesc",
    }

    last_error: Exception | None = None
    for attempt in range(3):
        try:
            _throttle()
            response = _SESSION.get(GDELT_URL, params=params, timeout=_REQUEST_TIMEOUT)
            if response.status_code == 429:
                delay = _rate_limit_delay(response)
                _COOLDOWN_UNTIL = max(
                    _COOLDOWN_UNTIL, time.monotonic() + delay
                )
                last_error = RuntimeError("HTTP 429")
                LOGGER.warning(
                    "GDELT rate limit hit; pausing new requests for %.0fs", delay
                )
                return [], FetchStatus(
                    rate_limited=True,
                    error="HTTP 429",
                    cooldown_until=_cooldown_until_datetime(),
                )
            if response.status_code >= 500:
                last_error = RuntimeError(f"HTTP {response.status_code}")
                time.sleep(2 * (attempt + 1))
                continue
            response.raise_for_status()
            try:
                payload = response.json()
            except ValueError:
                last_error = RuntimeError("non-JSON response")
                LOGGER.warning("GDELT returned non-JSON content: %s", response.text[:160])
                time.sleep(2 * (attempt + 1))
                continue
            articles = payload.get("articles") if isinstance(payload, dict) else None
            articles = articles or []
            with _CACHE_LOCK:
                _CACHE[cache_key] = (time.monotonic(), articles)
            return articles, FetchStatus()
        except requests.RequestException as exc:
            last_error = exc
            time.sleep(2 * (attempt + 1))

    LOGGER.warning("GDELT request failed after retries: %s", last_error)
    return [], FetchStatus(error=str(last_error or "unknown error"))


def fetch_articles_with_status(
    query: str,
    *,
    timespan: str | None = None,
    max_records: int | None = None,
) -> tuple[list[dict[str, Any]], FetchStatus]:
    """Return raw GDELT article dictionaries, using a ten-minute cache.

    The complete exchange is serialised by ``_FETCH_LOCK``. Waiting callers
    recheck the cache after acquiring the lock, so duplicate queries are served
    from the first request instead of hitting GDELT again.
    """
    span = timespan or settings.gdelt_timespan
    records = max_records or settings.gdelt_max_records
    cache_key = (query, span, records)

    with _FETCH_LOCK:
        return _fetch_articles_locked(query, span, records, cache_key)


def fetch_articles(
    query: str,
    *,
    timespan: str | None = None,
    max_records: int | None = None,
) -> list[dict[str, Any]]:
    """Backwards-compatible wrapper that discards the fetch status."""
    articles, _status = fetch_articles_with_status(
        query, timespan=timespan, max_records=max_records
    )
    return articles


def fetch_company_articles(company: Any) -> tuple[list[RawArticle], FetchStatus]:
    """Fetch and normalise recent articles for one company."""
    query = build_query(company)
    raw_articles, status = fetch_articles_with_status(query)
    parsed: list[RawArticle] = []
    seen: set[str] = set()
    for item in raw_articles:
        title = str(item.get("title") or "").strip()
        url = str(item.get("url") or "").strip()
        if len(title) < 8:
            continue
        key = url or title.lower()
        if key in seen:
            continue
        seen.add(key)
        parsed.append(
            RawArticle(
                title=title,
                url=url,
                source=str(item.get("domain") or item.get("sourcecountry") or "GDELT"),
                published_at=_parse_seendate(item.get("seendate")),
                summary="",
                language=str(item.get("language") or "en"),
                country_hint=item.get("sourcecountry"),
            )
        )
    LOGGER.info("GDELT: %d articles for %s", len(parsed), getattr(company, "ticker", "?"))
    return parsed, status
