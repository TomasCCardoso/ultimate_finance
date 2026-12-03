"""Event categorisation and relevance scoring.

The relevance score is a weighted sum of four interpretable factors:

``mention``
    Direct ticker/company-name mention (1.0), a product/alias mention (0.65)
    or no mention (0.0).
``location``
    Proximity to the company's key supply-chain locations, with a 1200 km
    exponential decay and a discount when the location was inferred.
``category``
    How much this kind of event usually matters for a chip/telecom company.
``freshness``
    Exponential decay with a 48-hour half-life.

Weights live in ``config.Settings`` (environment variables) and are
normalised, so changing one slider does not require code changes.
"""

from __future__ import annotations

import math
import re
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from ..config import settings

CATEGORY_LABELS: dict[str, str] = {
    "geopolitica": "Geopolítica",
    "resultados": "Resultados",
    "regulacao": "Regulação",
    "cadeia_abastecimento": "Cadeia de abastecimento",
    "tecnologia": "Tecnologia",
    "macro": "Macro",
    "outros": "Outros",
}

CATEGORY_WEIGHTS: dict[str, float] = {
    "regulacao": 1.0,
    "cadeia_abastecimento": 1.0,
    "geopolitica": 0.9,
    "resultados": 0.85,
    "tecnologia": 0.6,
    "macro": 0.5,
    "outros": 0.25,
}

KIND_LABELS: dict[str, str] = {
    "headquarters": "sede",
    "fab": "fabrico",
    "supplier": "fornecedor",
    "assembly": "montagem",
    "market": "mercado",
    "datacenter": "datacenter",
}

# Keyword rules are intentionally simple and explainable. Ties are broken by
# the order below, with regulation/supply-chain first because they matter most
# for the companies this project follows.
_CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "regulacao": (
        "regulator",
        "regulators",
        "regulador",
        "antitrust",
        "investigation",
        "investigação",
        "probe",
        "lawsuit",
        "court",
        "tribunal",
        "fine",
        "multa",
        "export control",
        "export controls",
        "export ban",
        "controlos de exportação",
        "sanctions",
        "sanções",
        "ban",
        "proibição",
        "sec ",
        "european commission",
        "tariff",
        "tariffs",
        "tarifa",
        "tarifas",
        "subpoena",
        "subpoenas",
        "lawmaker",
        "lawmakers",
        "congress",
        "congressional",
        "scrutiny",
        "restriction",
        "restrictions",
        "curb",
        "curbs",
        "testimony",
        "testify",
        "hearing",
        "hearings",
        "commerce department",
        "justice department",
        "doj",
        "regulatory",
        "prohibition",
    ),
    "cadeia_abastecimento": (
        "tsmc",
        "supplier",
        "fornecedor",
        "supply chain",
        "cadeia de abastecimento",
        "fab",
        "factory",
        "fábrica",
        "production",
        "produção",
        "capacity",
        "capacidade",
        "shortage",
        "escassez",
        "shipment",
        "entrega",
        "hbm",
        "packaging",
        "assembly",
        "montagem",
        "plant",
        "semiconductor",
        "semicondutor",
        "semiconductors",
        "chips",
        "chipmaker",
        "chipmakers",
        "foundry",
        "fabs",
        "manufacturing",
        "manufacture",
        "supply",
        "supplies",
        "wafer",
        "wafers",
        "lithography",
        "euv",
        "memory",
        "substrate",
        "expansion",
    ),
    "resultados": (
        "earnings",
        "revenue",
        "profit",
        "guidance",
        "quarterly",
        "quarter",
        "results",
        "forecast",
        "eps",
        "margin",
        "sales",
        "lucros",
        "receita",
        "resultados",
        "trimestre",
        "orientação",
        "margem",
        "vendas",
        "beat estimates",
        "misses estimates",
        "beats",
        "estimates",
        "fiscal",
        "full-year",
        "buyback",
        "dividend",
        "earnings call",
    ),
    "geopolitica": (
        "war",
        "guerra",
        "conflict",
        "conflito",
        "military",
        "militar",
        "tensions",
        "tensão",
        "tensões",
        "taiwan strait",
        "china taiwan",
        "election",
        "eleições",
        "nato",
        "ukraine",
        "middle east",
        "geopolitical",
        "geopolítica",
        "china",
        "taiwan",
        "beijing",
        "trade war",
        "export restrictions",
        "semiconductor war",
    ),
    "tecnologia": (
        "artificial intelligence",
        "inteligência artificial",
        "ai",
        "gpu",
        "chip",
        "chips",
        "semiconductor",
        "semiconductors",
        "launch",
        "lançamento",
        "product",
        "produto",
        "software",
        "data center",
        "data centre",
        "centro de dados",
        "cloud",
        "model",
        "modelo",
        "breakthrough",
        "supercomputer",
        "supercomputers",
        "robot",
        "robotics",
        "agents",
        "agentic",
        "platform",
    ),
    "macro": (
        "inflation",
        "inflação",
        "federal reserve",
        "fed",
        "interest rate",
        "juros",
        "gdp",
        "economy",
        "economia",
        "recession",
        "recessão",
        "unemployment",
        "desemprego",
        "jobs report",
        "stocks",
        "stock market",
        "dollar",
        "bond yields",
        "rate cut",
        "rate hike",
        "wall street",
    ),
}

_CATEGORY_PRIORITY = tuple(_CATEGORY_KEYWORDS) + ("outros",)


def _term_pattern(term: str) -> re.Pattern[str]:
    return re.compile(
        r"(?<![0-9A-Za-zÀ-ÿ])" + re.escape(term) + r"(?![0-9A-Za-zÀ-ÿ])",
        re.IGNORECASE,
    )


def _count_terms(text: str, terms: Sequence[str]) -> int:
    return sum(1 for term in terms if _term_pattern(term).search(text))


def infer_category(title: str, summary: str = "") -> str:
    """Classify a headline with keyword rules (deterministic and testable)."""
    text = f"{title} {summary}".strip()
    counts = {category: _count_terms(text, terms) for category, terms in _CATEGORY_KEYWORDS.items()}
    best = max(counts.values(), default=0)
    if best == 0:
        return "outros"
    for category in _CATEGORY_PRIORITY:
        if counts.get(category, 0) == best:
            return category
    return "outros"


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance between two decimal-degree coordinates."""
    radius = 6371.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(min(1.0, a)))


def _as_naive_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _normalised_weights(weights: Mapping[str, float] | None) -> dict[str, float]:
    source = dict(weights or settings.relevance_weights)
    defaults = {"mention": 0.25, "location": 0.25, "category": 0.25, "freshness": 0.25}
    cleaned = {
        key: max(0.0, float(source.get(key, 0.0)))
        for key in defaults
    }
    total = sum(cleaned.values())
    if total <= 0:
        return defaults
    return {key: value / total for key, value in cleaned.items()}


def score_relevance(
    *,
    company: Any,
    title: str,
    summary: str = "",
    category: str = "outros",
    published_at: datetime | None = None,
    lat: float | None = None,
    lon: float | None = None,
    locations: Sequence[Any] | None = None,
    location_inferred: bool = False,
    weights: Mapping[str, float] | None = None,
    now: datetime | None = None,
) -> tuple[float, str]:
    """Return ``(score, explanation)`` where score is in ``[0, 1]``.

    ``company`` only needs the attributes ``ticker``, ``name`` and optionally
    ``aliases``. ``locations`` is an iterable of objects with ``lat``, ``lon``,
    ``name``, ``kind`` and ``country``.
    """
    ticker = str(getattr(company, "ticker", "") or "").upper()
    name = str(getattr(company, "name", "") or "")
    aliases = [str(alias) for alias in (getattr(company, "aliases", None) or []) if alias]
    text = f"{title} {summary}".strip()
    text_lower = text.lower()

    # --- Direct mention -----------------------------------------------------
    mention = 0.0
    mention_note = ""
    if ticker and _term_pattern(ticker).search(text):
        mention = 1.0
        mention_note = f"menciona diretamente {ticker}"
    elif name and name.lower() in text_lower:
        mention = 1.0
        mention_note = f"menciona diretamente {name}"
    else:
        alias_hit = next(
            (
                alias
                for alias in aliases
                if alias
                and alias.lower() != name.lower()
                and _term_pattern(alias).search(text)
            ),
            None,
        )
        if alias_hit:
            mention = 0.65
            mention_note = f"refere {alias_hit}, termo associado a {ticker or name}"

    # --- Proximity to the supply chain -------------------------------------
    location_score = 0.0
    location_note = ""
    if lat is not None and lon is not None and locations:
        best_location = None
        best_distance = float("inf")
        for location in locations:
            loc_lat = getattr(location, "lat", None)
            loc_lon = getattr(location, "lon", None)
            if loc_lat is None or loc_lon is None:
                continue
            distance = haversine_km(lat, lon, float(loc_lat), float(loc_lon))
            if distance < best_distance:
                best_distance = distance
                best_location = location
        if best_location is not None:
            location_score = math.exp(-best_distance / 1200.0)
            if location_inferred:
                location_score *= 0.45
            loc_name = getattr(best_location, "name", "local-chave")
            loc_kind = KIND_LABELS.get(getattr(best_location, "kind", ""), "local")
            loc_country = getattr(best_location, "country", "")
            location_note = (
                f"ocorre a {best_distance:.0f} km de {loc_name} ({loc_kind}, {loc_country})"
            )
            if location_inferred:
                location_note += ", com localização inferida"

    # --- Category and freshness --------------------------------------------
    category_key = category if category in CATEGORY_WEIGHTS else "outros"
    category_factor = CATEGORY_WEIGHTS[category_key]

    published_naive = _as_naive_utc(published_at)
    now_naive = _as_naive_utc(now) or datetime.now(timezone.utc).replace(tzinfo=None)
    if published_naive is None:
        freshness = 0.5
        age_hours: float | None = None
    else:
        age_hours = max(0.0, (now_naive - published_naive).total_seconds() / 3600.0)
        freshness = 0.5 ** (age_hours / 48.0)

    factors = {
        "mention": mention,
        "location": location_score,
        "category": category_factor,
        "freshness": freshness,
    }
    weights_normalised = _normalised_weights(weights)
    score = sum(weights_normalised[key] * factors[key] for key in factors)
    score = round(max(0.0, min(1.0, score)), 3)

    parts: list[str] = []
    if mention_note:
        parts.append(mention_note)
    if location_note:
        parts.append(location_note)
    parts.append(f"categoria {CATEGORY_LABELS.get(category_key, 'Outros').lower()}")
    if age_hours is None:
        parts.append("data de publicação desconhecida")
    elif age_hours < 1:
        parts.append("publicado na última hora")
    elif age_hours < 48:
        parts.append(f"publicado há {age_hours:.0f} h")
    else:
        parts.append(f"publicado há {age_hours / 24:.0f} dias")

    explanation = "Sinalizado porque " + "; ".join(parts) + "."
    return score, explanation
