"""Seed the database from data/companies.json.

Run from the backend directory:

    python -m app.seed

The script is idempotent: existing companies are updated, their locations are
replaced with the curated list and their graph edges are rebuilt.
"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from .data_loader import all_relations, load_seed_data
from .db import SessionLocal, init_db
from .models import Company, CompanyRelation, Location

LOGGER = logging.getLogger(__name__)


def _apply_company_fields(company: Company, item: dict[str, Any]) -> None:
    company.name = str(item["name"])
    company.sector = str(item.get("sector", ""))
    company.hq_lat = float(item["hq_lat"])
    company.hq_lon = float(item["hq_lon"])
    company.hq_country = str(item.get("hq_country", ""))
    company.description = str(item.get("description", ""))
    company.keywords = list(item.get("keywords", []))
    company.aliases = list(item.get("aliases", []))
    company.is_tracked = True


def seed(db: Session, data: dict[str, Any] | None = None) -> dict[str, int]:
    """Insert or update all curated companies and their relations."""
    payload = data or load_seed_data()
    relations = all_relations()
    created = 0
    updated = 0

    for item in payload.get("companies", []):
        ticker = str(item["ticker"]).upper()
        company = db.scalar(select(Company).where(Company.ticker == ticker))
        if company is None:
            company = Company(ticker=ticker, name=str(item["name"]), hq_lat=0.0, hq_lon=0.0)
            db.add(company)
            db.flush()
            created += 1
        else:
            updated += 1

        _apply_company_fields(company, item)

        company.locations.clear()
        db.flush()
        for location in item.get("locations", []):
            company.locations.append(
                Location(
                    name=str(location["name"]),
                    kind=str(location["kind"]),
                    lat=float(location["lat"]),
                    lon=float(location["lon"]),
                    country=str(location.get("country", "")),
                    description=str(location.get("description", "")),
                )
            )

        db.execute(
            delete(CompanyRelation).where(CompanyRelation.company_id == company.id)
        )
        for edge in relations:
            if str(edge.get("from", "")).upper() == ticker:
                db.add(
                    CompanyRelation(
                        company_id=company.id,
                        related_ticker=str(edge.get("to", "")).upper(),
                        relation_type=str(edge.get("type", "same_sector")),
                    )
                )

    db.commit()
    LOGGER.info("Seed complete: %d created, %d updated", created, updated)
    return {"created": created, "updated": updated}


def seed_if_empty(db: Session) -> dict[str, int | bool]:
    """Seed only when there are no companies yet (safe to call at startup)."""
    count = int(db.scalar(select(func.count(Company.id))) or 0)
    if count == 0:
        result = seed(db)
        return {**result, "skipped": False}
    return {"created": 0, "updated": 0, "skipped": True}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    init_db()
    with SessionLocal() as session:
        summary = seed(session)
    print(f"Seed concluído: {summary}")
