"""Related-company discovery: graph edges, shared regions and correlations."""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta, timezone

import pandas as pd
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ..data_loader import all_relations, catalog_by_ticker
from ..models import Company, CompanyRelation, Event, PriceBar

LOGGER = logging.getLogger(__name__)

RELATION_LABELS = {
    "supplier": "Fornecedor",
    "customer": "Cliente",
    "competitor": "Concorrente",
    "partner": "Parceiro",
    "same_sector": "Mesmo setor",
}

RELATION_SCORES = {
    "supplier": 1.0,
    "customer": 0.95,
    "partner": 0.8,
    "competitor": 0.65,
    "same_sector": 0.45,
}

_INVERSE = {
    "supplier": "customer",
    "customer": "supplier",
    "competitor": "competitor",
    "partner": "partner",
    "same_sector": "same_sector",
}


def invert_relation(relation_type: str) -> str:
    """Return the same edge seen from the other company's perspective."""
    return _INVERSE.get(relation_type, "same_sector")


def _company_countries(company: Company) -> set[str]:
    countries = {company.hq_country} if company.hq_country else set()
    for location in company.locations:
        if location.country:
            countries.add(location.country)
    return countries


def _edge_map(db: Session, company: Company) -> dict[str, str]:
    """Return ``{other_ticker: relation_type}`` from the company's perspective."""
    edges: dict[str, str] = {}

    def add(ticker: str, relation_type: str) -> None:
        ticker = (ticker or "").upper()
        if not ticker or ticker == company.ticker:
            return
        relation_type = relation_type if relation_type in RELATION_LABELS else "same_sector"
        current = edges.get(ticker)
        if current is None or RELATION_SCORES.get(relation_type, 0) > RELATION_SCORES.get(current, 0):
            edges[ticker] = relation_type

    for relation in db.scalars(
        select(CompanyRelation).where(CompanyRelation.company_id == company.id)
    ).all():
        add(relation.related_ticker, relation.relation_type)

    incoming = db.execute(
        select(CompanyRelation, Company)
        .join(Company, Company.id == CompanyRelation.company_id)
        .where(
            CompanyRelation.related_ticker == company.ticker,
            Company.id != company.id,
        )
    ).all()
    for relation, source in incoming:
        add(source.ticker, invert_relation(relation.relation_type))

    # JSON edges cover catalog companies that are not tracked in the database.
    for edge in all_relations():
        source_ticker = str(edge.get("from", "")).upper()
        target_ticker = str(edge.get("to", "")).upper()
        relation_type = str(edge.get("type", "same_sector"))
        if source_ticker == company.ticker:
            add(target_ticker, relation_type)
        elif target_ticker == company.ticker:
            add(source_ticker, invert_relation(relation_type))
    return edges


def _correlation_12m(db: Session, company: Company, other: Company) -> float | None:
    cutoff = date.today() - timedelta(days=366)
    rows = db.execute(
        select(PriceBar.company_id, PriceBar.date, PriceBar.close).where(
            PriceBar.company_id.in_([company.id, other.id]),
            PriceBar.date >= cutoff,
        )
    ).all()
    series: dict[int, dict[date, float]] = {company.id: {}, other.id: {}}
    for company_id, bar_date, close in rows:
        if company_id in series:
            series[company_id][bar_date] = float(close)
    common = set(series[company.id]) & set(series[other.id])
    if len(common) < 40:
        return None
    dates = sorted(common)
    frame = pd.DataFrame(
        {
            "a": [series[company.id][day] for day in dates],
            "b": [series[other.id][day] for day in dates],
        },
        index=pd.to_datetime(dates),
    )
    returns = frame.pct_change().dropna()
    if len(returns) < 30:
        return None
    correlation = returns["a"].corr(returns["b"])
    if pd.isna(correlation):
        return None
    return round(float(correlation), 3)


def _relation_sentence(company: Company, target_name: str, relation_type: str) -> str:
    templates = {
        "supplier": f"{target_name} é fornecedor crítico da {company.ticker}",
        "customer": f"{target_name} é cliente da {company.ticker}",
        "competitor": f"{target_name} compete diretamente com a {company.ticker}",
        "partner": f"{target_name} é parceiro tecnológico da {company.ticker}",
        "same_sector": f"{target_name} atua no mesmo segmento da {company.ticker}",
    }
    return templates.get(relation_type, f"{target_name} está relacionada com a {company.ticker}")


def get_related(db: Session, company: Company) -> list[dict]:
    """Return related companies (tracked and catalog) with evidence."""
    edges = _edge_map(db, company)
    selected_countries = _company_countries(company)
    catalog = catalog_by_ticker()
    items: list[dict] = []

    for ticker, relation_type in edges.items():
        target_company = db.scalar(select(Company).where(Company.ticker == ticker))
        entry = catalog.get(ticker)
        if target_company is None and entry is None:
            continue
        if target_company is not None:
            name = target_company.name
            sector = target_company.sector
            hq_country = target_company.hq_country
            target_countries = _company_countries(target_company)
            tracked = bool(target_company.is_tracked)
            correlation = _correlation_12m(db, company, target_company)
            reason = _relation_sentence(company, name, relation_type)
        else:
            assert entry is not None
            name = str(entry.get("name", ticker))
            sector = str(entry.get("sector", ""))
            hq_country = str(entry.get("hq_country", ""))
            target_countries = set(entry.get("countries", []))
            if hq_country:
                target_countries.add(hq_country)
            tracked = False
            correlation = None
            reason = _relation_sentence(company, name, relation_type)

        common = sorted(selected_countries & target_countries)
        if common:
            reason += "; exposição comum a " + ", ".join(common)
        items.append(
            {
                "ticker": ticker,
                "name": name,
                "sector": sector,
                "hq_country": hq_country,
                "relation_type": relation_type,
                "relation_label": RELATION_LABELS.get(relation_type, "Relacionada"),
                "common_locations": common,
                "correlation_12m": correlation,
                "tracked": tracked,
                "reason": reason,
            }
        )

    items.sort(
        key=lambda item: (
            -RELATION_SCORES.get(item["relation_type"], 0),
            item["tracked"],
            item["ticker"],
        )
    )
    return items


def _recent_mention_sentiment(db: Session, entry: dict) -> tuple[float, int]:
    """Sentiment of recent coverage that mentions an untracked candidate."""
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=7)
    patterns = [f"%{entry.get('name', '')}%", f"%{entry.get('ticker', '')}%"]
    for alias in (entry.get("aliases") or [])[:2]:
        if alias and alias.lower() != str(entry.get("name", "")).lower():
            patterns.append(f"%{alias}%")
    conditions = []
    for pattern in patterns[:4]:
        conditions.append(Event.title.ilike(pattern))
        conditions.append(Event.summary.ilike(pattern))
    if not conditions:
        return 0.5, 0
    events = db.scalars(
        select(Event)
        .where(Event.published_at >= cutoff, or_(*conditions))
        .order_by(Event.published_at.desc())
        .limit(100)
    ).all()
    if not events:
        return 0.5, 0
    mapping = {"positive": 1.0, "negative": -1.0, "neutral": 0.0}
    average = sum(mapping.get(event.sentiment_label, 0.0) for event in events) / len(events)
    return (average + 1.0) / 2.0, len(events)


def get_suggestions(db: Session, company: Company) -> list[dict]:
    """Rank untracked related stocks by graph, shared regions and sentiment."""
    related = get_related(db, company)
    catalog = catalog_by_ticker()
    suggestions: list[dict] = []

    for item in related:
        if item["tracked"]:
            continue
        entry = catalog.get(item["ticker"])
        if entry is None:
            continue
        sentiment_score, mention_count = _recent_mention_sentiment(db, entry)
        common = item["common_locations"]
        region_score = 1.0 if len(common) >= 2 else (0.5 if common else 0.0)
        relation_score = RELATION_SCORES.get(item["relation_type"], 0.3)
        score = 0.55 * relation_score + 0.25 * region_score + 0.20 * sentiment_score

        reason = item["reason"]
        if mention_count >= 2:
            tone = "positivo" if sentiment_score > 0.55 else ("negativo" if sentiment_score < 0.45 else "neutro")
            reason += f"; {mention_count} menções recentes com tom {tone}"
        else:
            reason += "; sem sinal de sentimento recente nas notícias recolhidas"

        suggestions.append({**item, "score": round(score, 3), "reason": reason})

    suggestions.sort(key=lambda item: (-item["score"], item["ticker"]))
    return suggestions
