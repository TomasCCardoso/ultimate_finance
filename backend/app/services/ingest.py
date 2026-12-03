"""Article enrichment, deduplication and persistence."""

from __future__ import annotations

import hashlib
import logging
import re
import threading
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import SessionLocal
from ..models import Company, Event, NewsSyncState
from . import finnhub, gdelt
from .articles import RawArticle
from .geocoding import infer_location
from .relevance import infer_category, score_relevance
from .sentiment import get_analyzer

LOGGER = logging.getLogger(__name__)

# Scheduled and manual collections share this lock. Serialising the whole job
# (not only the HTTP call) prevents overlapping SQLite writes and duplicate
# GDELT/Finnhub work when both paths fire at the same time.
_INGEST_LOCK = threading.Lock()

_TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "gclid",
    "fbclid",
    "ref",
}


def _utc_naive(value: datetime) -> datetime:
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def normalize_url(url: str) -> str:
    """Normalise a URL for deduplication (host, path and meaningful query)."""
    if not url:
        return ""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return ""
    if parts.scheme not in {"http", "https"}:
        return ""
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    path = parts.path.rstrip("/")
    query = urlencode(
        [(key, value) for key, value in parse_qsl(parts.query, keep_blank_values=False) if key.lower() not in _TRACKING_PARAMS]
    )
    return urlunsplit((parts.scheme, host, path, query, ""))


def normalize_title(title: str) -> str:
    """Lower-case a headline and remove punctuation for near-duplicate checks."""
    cleaned = re.sub(r"[^0-9a-zà-ÿ]+", " ", (title or "").lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def build_dedupe_key(url: str, title: str) -> str:
    normalized = normalize_url(url) or normalize_title(title)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:48]


def _is_near_duplicate(normalized_title: str, existing_titles: list[str]) -> bool:
    if len(normalized_title) < 20:
        return False
    for candidate in existing_titles:
        if abs(len(candidate) - len(normalized_title)) > 25:
            continue
        if SequenceMatcher(None, normalized_title, candidate).ratio() >= 0.90:
            return True
    return False


def _existing_keys(db: Session, keys: list[str]) -> set[str]:
    found: set[str] = set()
    for start in range(0, len(keys), 400):
        chunk = keys[start : start + 400]
        found.update(
            db.scalars(select(Event.dedupe_key).where(Event.dedupe_key.in_(chunk))).all()
        )
    return found


def _recent_titles(db: Session, company_id: int) -> list[str]:
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=14)
    rows = db.scalars(
        select(Event.title)
        .where(Event.company_id == company_id, Event.published_at >= cutoff)
        .order_by(Event.published_at.desc())
        .limit(400)
    ).all()
    return [normalize_title(title) for title in rows]


def store_articles(db: Session, company: Company, articles: list[RawArticle]) -> int:
    """Enrich and insert new articles, returning the number of new events."""
    if not articles:
        return 0

    candidates: list[tuple[RawArticle, str, str]] = []
    for article in articles:
        title = (article.title or "").strip()[:500]
        if len(title) < 8:
            continue
        normalized_title = normalize_title(title)
        if not normalized_title:
            continue
        candidates.append(
            (article, build_dedupe_key(article.url, title), normalized_title)
        )

    existing_keys = _existing_keys(db, [key for _article, key, _title in candidates])
    recent_titles = _recent_titles(db, company.id)
    accepted: list[tuple[RawArticle, str, str]] = []
    seen_titles: list[str] = []

    for article, key, normalized_title in candidates:
        if key in existing_keys:
            continue
        if _is_near_duplicate(normalized_title, recent_titles + seen_titles):
            continue
        existing_keys.add(key)
        seen_titles.append(normalized_title)
        accepted.append((article, key, normalized_title))

    if not accepted:
        return 0

    analyzer = get_analyzer()
    texts = [
        f"{article.title}. {article.summary}".strip()
        for article, _key, _title in accepted
    ]
    sentiments = analyzer.classify_batch(texts)
    locations = list(company.locations)
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    for (article, key, _normalized_title), sentiment in zip(accepted, sentiments):
        published_at = _utc_naive(article.published_at)
        if published_at > now + timedelta(hours=6):
            published_at = now
        text = f"{article.title} {article.summary}".strip()
        category = infer_category(article.title, article.summary)
        guess = infer_location(
            text,
            country_hint=article.country_hint,
            fallback=(company.hq_lat, company.hq_lon, company.hq_country),
        )
        lat = guess.lat if guess else None
        lon = guess.lon if guess else None
        country = guess.country if guess else company.hq_country
        location_inferred = guess.inferred if guess else True

        relevance, explanation = score_relevance(
            company=company,
            title=article.title,
            summary=article.summary,
            category=category,
            published_at=published_at,
            lat=lat,
            lon=lon,
            locations=locations,
            location_inferred=location_inferred,
            now=now,
        )

        db.add(
            Event(
                company_id=company.id,
                title=article.title.strip()[:500],
                summary=(article.summary or "").strip(),
                url=(article.url or "").strip()[:1200],
                source=(article.source or "").strip()[:200],
                published_at=published_at,
                lat=lat,
                lon=lon,
                country=country[:120],
                sentiment_label=sentiment.label,
                sentiment_score=float(sentiment.score),
                relevance=relevance,
                relevance_explanation=explanation,
                category=category,
                language=(article.language or "en")[:16],
                location_inferred=location_inferred,
                dedupe_key=key,
            )
        )

    try:
        db.commit()
    except Exception:
        db.rollback()
        LOGGER.exception("Could not persist articles for %s", company.ticker)
        return 0

    LOGGER.info("%s: stored %d new events", company.ticker, len(accepted))
    return len(accepted)


def _sync_state(db: Session, company: Company) -> NewsSyncState:
    """Return the persisted sync state, creating it lazily for old databases."""
    state = db.scalar(
        select(NewsSyncState).where(NewsSyncState.company_id == company.id)
    )
    if state is None:
        state = NewsSyncState(company_id=company.id)
        db.add(state)
        db.flush()
    return state


def refresh_company_news(db: Session, company: Company) -> int:
    """Collect GDELT and (if configured) Finnhub news for one company.

    The attempt timestamp is persisted before the network call so a crash cannot
    make the same company monopolise the next rotation. A rate limit is stored
    as a per-company cooldown; meanwhile the endpoint keeps serving the events
    already present in SQLite instead of hiding them.
    """
    state = _sync_state(db, company)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    state.last_attempt_at = now
    state.updated_at = now
    db.commit()

    articles: list[RawArticle] = []
    if state.cooldown_until is not None and state.cooldown_until > now:
        LOGGER.info(
            "%s: GDELT cooldown active until %s; keeping stored events",
            company.ticker,
            state.cooldown_until.isoformat(timespec="seconds"),
        )
    else:
        try:
            fetched, status = gdelt.fetch_company_articles(company)
            articles.extend(fetched)
            if status.rate_limited:
                state.cooldown_until = status.cooldown_until or now + timedelta(minutes=1)
                state.consecutive_failures += 1
                state.last_error = (status.error or "GDELT rate limited")[:240]
                LOGGER.warning(
                    "%s: GDELT rate limited; keeping stored events until %s",
                    company.ticker,
                    state.cooldown_until.isoformat(timespec="seconds"),
                )
            elif status.error:
                state.consecutive_failures += 1
                state.last_error = status.error[:240]
                LOGGER.warning(
                    "%s: GDELT fetch failed (%s); keeping stored events",
                    company.ticker,
                    status.error,
                )
            else:
                state.last_success_at = now
                state.consecutive_failures = 0
                state.last_error = ""
                state.cooldown_until = None
        except Exception as exc:
            state.consecutive_failures += 1
            state.last_error = f"GDELT: {type(exc).__name__}"[:240]
            LOGGER.exception("GDELT ingestion failed for %s", company.ticker)

    try:
        articles.extend(finnhub.fetch_company_articles(company))
    except Exception:
        LOGGER.exception("Finnhub ingestion failed for %s", company.ticker)

    db.commit()
    return store_articles(db, company, articles)


def refresh_all_news(db: Session) -> dict[str, int]:
    """Refresh every tracked company in least-recently-attempted order.

    Sorting by the persisted attempt time makes the collection round-robin. If a
    rate limited company is skipped, its attempt moves to the end and the next
    company gets a chance in the same run.
    """
    companies = list(
        db.scalars(select(Company).where(Company.is_tracked.is_(True))).all()
    )
    states = {
        state.company_id: state
        for state in db.scalars(select(NewsSyncState)).all()
    }

    def rotation_key(company: Company) -> tuple[int, float, int]:
        state = states.get(company.id)
        attempted = state.last_attempt_at if state else None
        if attempted is None:
            # New companies get the first opportunity before the established
            # round-robin order.
            return (0, 0.0, company.id)
        return (
            1,
            -(attempted - datetime.min).total_seconds(),
            company.id,
        )

    # Most recently attempted first. With every company attempted in a run,
    # consecutive calls therefore alternate the starting company.
    companies.sort(key=rotation_key)
    if companies:
        LOGGER.info(
            "News refresh order: %s", ", ".join(company.ticker for company in companies)
        )

    result: dict[str, int] = {}
    for company in companies:
        try:
            result[company.ticker] = refresh_company_news(db, company)
        except Exception:
            LOGGER.exception("News refresh failed for %s", company.ticker)
            result[company.ticker] = 0
    return result


def _refresh_company_job(ticker: str) -> None:
    with SessionLocal() as db:
        company = db.scalar(select(Company).where(Company.ticker == ticker.upper()))
        if company is None:
            LOGGER.warning("Refresh requested for unknown ticker %s", ticker)
            return
        refresh_company_news(db, company)


def _refresh_all_job() -> None:
    with SessionLocal() as db:
        refresh_all_news(db)


def refresh_company_job(ticker: str) -> None:
    """Background-friendly wrapper that serialises collection jobs."""
    with _INGEST_LOCK:
        _refresh_company_job(ticker)


def refresh_all_job() -> None:
    """Scheduler wrapper that serialises collection jobs."""
    with _INGEST_LOCK:
        _refresh_all_job()
