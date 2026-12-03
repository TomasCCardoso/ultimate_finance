"""FastAPI application entry point.

Run from the backend directory:

    uvicorn app.main:app --reload
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import settings
from .db import SessionLocal, get_db, init_db
from .models import Company, Event, PriceBar
from .routers import analysis, companies, events, prices as prices_router
from .seed import seed_if_empty
from .services import prices
from .services.ingest import refresh_all_job
from .services.prices import PriceDataError

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
LOGGER = logging.getLogger(__name__)


def _refresh_prices_job() -> None:
    """Periodic price cache update; errors are isolated per company."""
    with SessionLocal() as db:
        companies_list = db.scalars(
            select(Company).where(Company.is_tracked.is_(True))
        ).all()
        for company in companies_list:
            try:
                prices.refresh_company_prices(db, company)
            except PriceDataError as exc:
                LOGGER.warning("Scheduled price refresh failed for %s: %s", company.ticker, exc)
            except Exception:
                LOGGER.exception("Unexpected price refresh error for %s", company.ticker)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialise the database, seed demo data and start background jobs."""
    init_db()
    with SessionLocal() as db:
        summary = seed_if_empty(db)
        if not summary.get("skipped"):
            LOGGER.info("Seeded companies on startup: %s", summary)

    scheduler: BackgroundScheduler | None = None
    if settings.enable_scheduler:
        scheduler = BackgroundScheduler(timezone="UTC")
        scheduler.add_job(
            refresh_all_job,
            "interval",
            minutes=settings.news_refresh_minutes,
            next_run_time=datetime.now(timezone.utc) + timedelta(seconds=20),
            id="news-refresh",
            max_instances=1,
            coalesce=True,
        )
        scheduler.add_job(
            _refresh_prices_job,
            "interval",
            minutes=settings.prices_refresh_minutes,
            next_run_time=datetime.now(timezone.utc) + timedelta(seconds=60),
            id="price-refresh",
            max_instances=1,
            coalesce=True,
        )
        scheduler.start()
        LOGGER.info(
            "Scheduler started: news every %s min, prices every %s min",
            settings.news_refresh_minutes,
            settings.prices_refresh_minutes,
        )

    try:
        yield
    finally:
        if scheduler is not None:
            scheduler.shutdown(wait=False)


app = FastAPI(
    title=settings.app_name,
    description=(
        "Globo 3D de notícias geolocalizadas e investimentos. "
        "Ferramenta informativa, não é aconselhamento financeiro."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
    max_age=3600,
)

app.include_router(companies.router)
app.include_router(events.router)
app.include_router(prices_router.router)
app.include_router(analysis.router)


@app.get("/api/health", tags=["system"])
def health(db: Session = Depends(get_db)) -> dict:
    """Small diagnostics endpoint used by the UI status line."""
    return {
        "status": "ok",
        "companies": int(db.scalar(select(func.count(Company.id))) or 0),
        "events": int(db.scalar(select(func.count(Event.id))) or 0),
        "price_bars": int(db.scalar(select(func.count(PriceBar.id))) or 0),
        "scheduler_enabled": settings.enable_scheduler,
        "finnhub_configured": bool(settings.finnhub_api_key),
        "sentiment_backend": settings.sentiment_backend,
        "data_warning": "Preços e notícias podem ter atraso; não é aconselhamento financeiro.",
    }


if settings.frontend_dir.exists():
    app.mount(
        "/",
        StaticFiles(directory=str(settings.frontend_dir), html=True),
        name="frontend",
    )
else:  # pragma: no cover - defensive for unusual deployments
    LOGGER.warning("Frontend directory not found at %s", settings.frontend_dir)
