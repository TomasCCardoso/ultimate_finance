"""Company, location and relationship endpoints."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from ..data_loader import all_relations, catalog_by_ticker
from ..db import get_db
from ..models import Company, CompanyRelation, Event, Location
from ..schemas import (
    CompanyCreate,
    CompanyDetail,
    CompanyOut,
    LocationOut,
    RelatedResponse,
    SentimentResponse,
    SuggestionsResponse,
    WindowSentimentOut,
)
from ..services.discovery import get_related, get_suggestions, invert_relation

router = APIRouter(prefix="/api/companies", tags=["companies"])


def _company_or_404(db: Session, ticker: str) -> Company:
    company = db.scalar(
        select(Company)
        .options(selectinload(Company.locations))
        .where(Company.ticker == ticker.upper())
    )
    if company is None:
        raise HTTPException(status_code=404, detail=f"Empresa {ticker.upper()} não encontrada")
    return company


@router.get("", response_model=list[CompanyOut])
def list_companies(db: Session = Depends(get_db)) -> list[Company]:
    """List companies followed by the user."""
    return list(
        db.scalars(
            select(Company).where(Company.is_tracked.is_(True)).order_by(Company.id)
        ).all()
    )


@router.get("/{ticker}", response_model=CompanyDetail)
def get_company(ticker: str, db: Session = Depends(get_db)) -> Company:
    """Return a company and its curated locations."""
    return _company_or_404(db, ticker)


@router.get("/{ticker}/locations", response_model=list[LocationOut])
def get_locations(ticker: str, db: Session = Depends(get_db)) -> list[Location]:
    """Return only the supply-chain locations of a company."""
    return _company_or_404(db, ticker).locations


@router.get("/{ticker}/sentiment", response_model=SentimentResponse)
def get_company_sentiment(ticker: str, db: Session = Depends(get_db)) -> SentimentResponse:
    """Relevance-weighted average sentiment over the last 24 hours and 7 days."""
    company = _company_or_404(db, ticker)
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    weights = {"positive": 1.0, "negative": -1.0, "neutral": 0.0}
    windows: list[WindowSentimentOut] = []
    for hours, label in ((24, "24h"), (168, "7d")):
        events = db.scalars(
            select(Event).where(
                Event.company_id == company.id,
                Event.published_at >= now - timedelta(hours=hours),
            )
        ).all()
        if not events:
            windows.append(WindowSentimentOut(window=label, avg_score=None, label="neutral", count=0))
            continue
        total_weight = sum(max(event.relevance, 0.05) for event in events)
        average = sum(
            weights.get(event.sentiment_label, 0.0) * max(event.relevance, 0.05)
            for event in events
        ) / total_weight
        sentiment_label = "positive" if average > 0.15 else ("negative" if average < -0.15 else "neutral")
        windows.append(
            WindowSentimentOut(
                window=label,
                avg_score=round(average, 3),
                label=sentiment_label,
                count=len(events),
            )
        )
    return SentimentResponse(ticker=company.ticker, windows=windows)


@router.get("/{ticker}/related", response_model=RelatedResponse)
def get_related_companies(ticker: str, db: Session = Depends(get_db)) -> RelatedResponse:
    """List related companies with co-locations and 12-month correlation."""
    company = _company_or_404(db, ticker)
    return RelatedResponse(ticker=company.ticker, items=get_related(db, company))


@router.get("/{ticker}/suggestions", response_model=SuggestionsResponse)
def get_company_suggestions(ticker: str, db: Session = Depends(get_db)) -> SuggestionsResponse:
    """Suggest untracked companies ranked by graph, regions and recent sentiment."""
    company = _company_or_404(db, ticker)
    return SuggestionsResponse(ticker=company.ticker, items=get_suggestions(db, company))


@router.post("", response_model=CompanyDetail, status_code=status.HTTP_201_CREATED)
def create_company(payload: CompanyCreate, db: Session = Depends(get_db)) -> Company:
    """Add a company explicitly or from the curated catalog."""
    ticker = payload.ticker.upper()
    if db.scalar(select(Company).where(Company.ticker == ticker)) is not None:
        raise HTTPException(status_code=409, detail=f"{ticker} já está a ser acompanhada")

    entry = catalog_by_ticker().get(ticker) if payload.use_catalog else None
    name = payload.name or (entry or {}).get("name")
    hq_lat = payload.hq_lat if payload.hq_lat is not None else (entry or {}).get("hq_lat")
    hq_lon = payload.hq_lon if payload.hq_lon is not None else (entry or {}).get("hq_lon")
    hq_country = payload.hq_country or (entry or {}).get("hq_country") or ""
    sector = payload.sector or (entry or {}).get("sector") or ""
    description = payload.description or (entry or {}).get("description") or ""

    if not name or hq_lat is None or hq_lon is None:
        raise HTTPException(
            status_code=422,
            detail=(
                "Fornece nome e coordenadas da sede, ou usa uma empresa do catálogo "
                "(POST /api/companies com {\"ticker\": \"TSM\"})."
            ),
        )

    location_payload = [location.model_dump() for location in payload.locations]
    if not location_payload and entry:
        location_payload = list(entry.get("locations", []))
    if not any(location["kind"] == "headquarters" for location in location_payload):
        location_payload.insert(
            0,
            {
                "name": f"Sede — {hq_country or ticker}",
                "kind": "headquarters",
                "lat": float(hq_lat),
                "lon": float(hq_lon),
                "country": hq_country,
                "description": "Sede da empresa adicionada pelo utilizador.",
            },
        )

    company = Company(
        ticker=ticker,
        name=str(name)[:160],
        sector=str(sector)[:120],
        hq_lat=float(hq_lat),
        hq_lon=float(hq_lon),
        hq_country=str(hq_country)[:80],
        description=str(description),
        keywords=list((entry or {}).get("keywords", [])),
        aliases=list((entry or {}).get("aliases", [])),
        is_tracked=True,
    )
    db.add(company)
    db.flush()

    for location in location_payload:
        company.locations.append(
            Location(
                name=str(location["name"])[:160],
                kind=str(location["kind"]),
                lat=float(location["lat"]),
                lon=float(location["lon"]),
                country=str(location.get("country", ""))[:80],
                description=str(location.get("description", "")),
            )
        )

    # Build both outgoing and incoming labelled edges for the new node.
    db.execute(delete(CompanyRelation).where(CompanyRelation.company_id == company.id))
    existing_relations: set[tuple[str, str]] = set()
    for edge in all_relations():
        source = str(edge.get("from", "")).upper()
        target = str(edge.get("to", "")).upper()
        relation_type = str(edge.get("type", "same_sector"))
        if source == ticker:
            candidate = (target, relation_type)
        elif target == ticker:
            candidate = (source, invert_relation(relation_type))
        else:
            continue
        if candidate in existing_relations:
            continue
        existing_relations.add(candidate)
        db.add(
            CompanyRelation(
                company_id=company.id,
                related_ticker=candidate[0],
                relation_type=candidate[1],
            )
        )

    db.commit()
    return _company_or_404(db, ticker)
