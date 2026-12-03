"""News event endpoints."""

from __future__ import annotations

import threading
from datetime import datetime, timezone

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from ..db import get_db
from ..models import Company, Event, NewsSyncState, utcnow_naive
from ..schemas import CategoryName, EventListOut, EventOut, FeedStatusOut
from ..services.ingest import refresh_all_job, refresh_company_job

router = APIRouter(prefix="/api/events", tags=["events"])

_refresh_lock = threading.Lock()


def _naive_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _feed_status(db: Session, company: Company) -> FeedStatusOut:
    """Describe freshness without removing events already stored."""
    state = db.scalar(
        select(NewsSyncState).where(NewsSyncState.company_id == company.id)
    )
    if state is None:
        return FeedStatusOut(
            ticker=company.ticker,
            state="unknown",
            message="Ainda não há uma recolha registada para esta empresa.",
        )

    now = utcnow_naive()
    if state.cooldown_until is not None and state.cooldown_until > now:
        return FeedStatusOut(
            ticker=company.ticker,
            state="rate_limited",
            stale=True,
            last_success_at=state.last_success_at,
            cooldown_until=state.cooldown_until,
            consecutive_failures=state.consecutive_failures,
            message=(
                "O GDELT limitou temporariamente os pedidos; a mostrar as "
                "notícias já recolhidas."
            ),
        )
    if state.last_error:
        return FeedStatusOut(
            ticker=company.ticker,
            state="error",
            stale=True,
            last_success_at=state.last_success_at,
            consecutive_failures=state.consecutive_failures,
            message=(
                "A última recolha falhou; a mostrar as notícias já recolhidas."
            ),
        )
    if state.last_success_at is not None:
        return FeedStatusOut(
            ticker=company.ticker,
            state="ok",
            last_success_at=state.last_success_at,
            consecutive_failures=state.consecutive_failures,
        )
    return FeedStatusOut(
        ticker=company.ticker,
        state="unknown",
        consecutive_failures=state.consecutive_failures,
        message="A primeira recolha ainda não terminou.",
    )


@router.get("", response_model=EventListOut)
def list_events(
    ticker: str | None = Query(default=None, max_length=16),
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
    category: CategoryName | None = Query(default=None),
    min_relevance: float = Query(default=0.0, ge=0.0, le=1.0),
    limit: int = Query(default=200, ge=1, le=500),
    db: Session = Depends(get_db),
) -> EventListOut:
    """List recent geolocated events, newest first."""
    stmt = select(Event).options(joinedload(Event.company))
    company: Company | None = None
    if ticker:
        company = db.scalar(
            select(Company).where(Company.ticker == ticker.upper())
        )
        if company is None:
            return EventListOut(
                items=[], count=0, server_time=utcnow_naive(), feed=None
            )
        stmt = stmt.where(Event.company_id == company.id)
    start = _naive_utc(from_)
    end = _naive_utc(to)
    if start:
        stmt = stmt.where(Event.published_at >= start)
    if end:
        stmt = stmt.where(Event.published_at <= end)
    if category:
        stmt = stmt.where(Event.category == category)
    if min_relevance > 0:
        stmt = stmt.where(Event.relevance >= min_relevance)
    stmt = stmt.order_by(Event.published_at.desc()).limit(limit)
    items = list(db.scalars(stmt).unique().all())
    return EventListOut(
        items=items,
        count=len(items),
        server_time=utcnow_naive(),
        feed=_feed_status(db, company) if company is not None else None,
    )


@router.get("/{event_id}", response_model=EventOut)
def get_event(event_id: int, db: Session = Depends(get_db)) -> Event:
    """Return a single event, including its relevance explanation."""
    event = db.scalar(
        select(Event).options(joinedload(Event.company)).where(Event.id == event_id)
    )
    if event is None:
        raise HTTPException(status_code=404, detail="Evento não encontrado")
    return event


@router.post("/refresh")
def refresh_news(
    background_tasks: BackgroundTasks,
    ticker: str | None = Query(default=None, max_length=16),
    db: Session = Depends(get_db),
) -> dict[str, str | None]:
    """Trigger news collection without blocking the request.

    A process-local lock prevents overlapping manual refreshes; the scheduled
    job remains independent but deduplication makes that safe.
    """
    normalized = ticker.upper() if ticker else None
    if normalized and db.scalar(select(Company).where(Company.ticker == normalized)) is None:
        raise HTTPException(status_code=404, detail=f"Empresa {normalized} não encontrada")
    if not _refresh_lock.acquire(blocking=False):
        raise HTTPException(status_code=429, detail="Já existe uma atualização de notícias em curso")

    def _run() -> None:
        try:
            if normalized:
                refresh_company_job(normalized)
            else:
                refresh_all_job()
        finally:
            _refresh_lock.release()

    background_tasks.add_task(_run)
    return {
        "status": "accepted",
        "ticker": normalized,
        "message": "A recolha de notícias foi iniciada; pode demorar alguns segundos.",
    }
