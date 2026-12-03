from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

from app.services.relevance import haversine_km, infer_category, score_relevance

NOW = datetime(2026, 1, 10, 12, 0, 0)

COMPANY = SimpleNamespace(
    ticker="NVDA",
    name="NVIDIA Corporation",
    aliases=["NVIDIA", "NVDA", "Blackwell"],
)

LOCATIONS = [
    SimpleNamespace(
        lat=24.781,
        lon=121.003,
        name="TSMC — Hsinchu",
        kind="fab",
        country="Taiwan",
    ),
    SimpleNamespace(
        lat=37.272,
        lon=127.435,
        name="SK Hynix — Icheon",
        kind="supplier",
        country="South Korea",
    ),
]


def _score(**overrides):
    arguments = {
        "company": COMPANY,
        "title": "NVDA expands AI chip production",
        "summary": "",
        "category": "cadeia_abastecimento",
        "published_at": NOW - timedelta(hours=2),
        "lat": 24.78,
        "lon": 121.0,
        "locations": LOCATIONS,
        "location_inferred": False,
        "now": NOW,
    }
    arguments.update(overrides)
    return score_relevance(**arguments)


def test_category_rules():
    assert infer_category("NVIDIA earnings beat estimates") == "resultados"
    assert infer_category("TSMC fab expansion in Taiwan") == "cadeia_abastecimento"
    assert infer_category("US export controls hit chipmakers") == "regulacao"
    assert infer_category("Markets steady ahead of the weekend") == "outros"


def test_relevance_is_bounded_and_orders_obvious_cases():
    strong, explanation = _score()
    weak, _ = _score(
        title="Weather forecast for the weekend",
        category="outros",
        published_at=NOW - timedelta(days=20),
        lat=-33.86,
        lon=151.2,
    )
    assert 0 <= weak < strong <= 1
    assert "menciona diretamente NVDA" in explanation
    assert "TSMC" in explanation


def test_ticker_mention_beats_alias_only():
    ticker_score, _ = _score(title="NVDA rises after update")
    alias_score, _ = _score(title="Blackwell demand rises after update")
    assert ticker_score > alias_score


def test_fresher_and_closer_events_score_higher():
    fresh, _ = _score(published_at=NOW - timedelta(hours=1))
    stale, _ = _score(published_at=NOW - timedelta(days=9))
    assert fresh > stale

    close, _ = _score()
    far, _ = _score(lat=51.5, lon=-0.12)
    assert close > far


def test_inferred_locations_are_discounted():
    explicit, _ = _score(location_inferred=False)
    inferred, _ = _score(location_inferred=True)
    assert explicit > inferred


def test_category_weight_changes_score():
    supply, _ = _score(category="cadeia_abastecimento")
    macro, _ = _score(category="macro")
    assert supply > macro


def test_haversine_distance_is_symmetric():
    distance = haversine_km(24.781, 121.003, 37.272, 127.435)
    assert distance == haversine_km(37.272, 127.435, 24.781, 121.003)
    assert 1400 < distance < 1800
