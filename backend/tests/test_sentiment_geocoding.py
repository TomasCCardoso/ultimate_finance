from __future__ import annotations

from types import SimpleNamespace

from app.services.geocoding import infer_location
from app.services.sentiment import get_analyzer


def test_lexicon_sentiment_positive_and_negative():
    analyzer = get_analyzer()
    positive = analyzer.classify("NVIDIA beats estimates with record revenue and strong demand")
    negative = analyzer.classify("NVIDIA misses estimates, cuts guidance and faces an investigation")

    assert positive.label == "positive"
    assert positive.engine == "lexicon"
    assert negative.label == "negative"
    assert negative.score > 0.5


def test_sentiment_batch_preserves_order():
    analyzer = get_analyzer()
    results = analyzer.classify_batch(
        [
            "Strong profit growth",
            "Weak sales and a profit warning",
            "The company published a statement",
        ]
    )
    assert len(results) == 3
    assert results[0].label == "positive"
    assert results[1].label == "negative"
    assert results[2].label == "neutral"


def test_geocoding_prefers_city_then_country():
    city = infer_location("TSMC expands its Hsinchu fab")
    assert city is not None
    assert city.country == "Taiwan"
    assert city.place == "Hsinchu"
    assert city.inferred is False

    country = infer_location("New rules affect semiconductor exports from the Netherlands")
    assert country is not None
    assert country.country == "Netherlands"
    assert country.inferred is True


def test_geocoding_falls_back_to_headquarters():
    company = SimpleNamespace(hq_lat=37.37, hq_lon=-121.97, hq_country="United States")
    guess = infer_location("A generic market update", fallback=company)
    assert guess is not None
    assert guess.lat == 37.37
    assert guess.country == "United States"
    assert guess.inferred is True
    assert guess.place == "Sede da empresa"
