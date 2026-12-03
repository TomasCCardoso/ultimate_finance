from __future__ import annotations

from datetime import datetime, time
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

from app.services.event_study import compute_car, impact_by_category

DATES = pd.bdate_range("2024-01-01", periods=260)


def _synthetic_prices(ar_injections: dict[int, float] | None = None):
    """Build prices whose returns follow a known market model plus event AR."""
    rng = np.random.default_rng(7)
    index = DATES[1:]
    market_returns = pd.Series(rng.normal(0.0002, 0.009, len(index)), index=index)
    stock_returns = 0.0001 + 1.2 * market_returns + pd.Series(
        rng.normal(0.0, 0.0015, len(index)), index=index
    )
    for position, shock in (ar_injections or {}).items():
        stock_returns.iloc[position : position + 6] += shock
    market_prices = 100 * (1 + market_returns).cumprod()
    stock_prices = 100 * (1 + stock_returns).cumprod()
    return stock_prices, market_prices, stock_returns


def test_market_model_recovers_beta_and_positive_event_ar():
    event_date = DATES[190].date()
    event_position = int(DATES[1:].searchsorted(pd.Timestamp(event_date)))
    stock_prices, market_prices, _ = _synthetic_prices({event_position: 0.012})

    result = compute_car(stock_prices, market_prices, event_date, 5)

    assert result is not None
    assert result.beta == pytest.approx(1.2, abs=0.08)
    assert result.car > 0.03
    assert result.estimation_observations == 120
    assert result.window == "0,+5"


def test_insufficient_history_returns_none():
    stock_prices, market_prices, _ = _synthetic_prices()
    short_stock = stock_prices.iloc[-30:]
    short_market = market_prices.iloc[-30:]
    assert compute_car(short_stock, short_market, DATES[-5].date(), 5) is None


def test_impact_by_category_aggregates_three_events():
    event_positions = [150, 175, 200]
    injections = {position: 0.01 for position in event_positions}
    stock_prices, market_prices, _ = _synthetic_prices(injections)

    events = [
        SimpleNamespace(
            category="cadeia_abastecimento",
            relevance=0.8,
            published_at=datetime.combine(DATES[position].date(), time(12, 0)),
        )
        for position in event_positions
    ]

    results = impact_by_category(events, stock_prices, market_prices, windows=(1, 5))

    assert len(results) == 1
    category = results[0]
    assert category["category"] == "cadeia_abastecimento"
    assert category["n_events"] == 3
    assert [window["window"] for window in category["windows"]] == ["0,+1", "0,+5"]
    assert all(window["n"] == 3 for window in category["windows"])
    assert all(window["mean_car"] is not None for window in category["windows"])
    assert category["windows"][1]["mean_car"] > 0


def test_low_relevance_events_are_ignored():
    stock_prices, market_prices, _ = _synthetic_prices()
    event = SimpleNamespace(
        category="tecnologia",
        relevance=0.1,
        published_at=datetime.combine(DATES[190].date(), time(12, 0)),
    )
    assert impact_by_category([event], stock_prices, market_prices) == []
