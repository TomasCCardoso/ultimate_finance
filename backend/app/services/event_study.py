"""Event-study maths: market model, abnormal returns, CAR and aggregation.

For each event we estimate

    R_i,t = alpha_i + beta_i * R_m,t + epsilon_i,t

on a pre-event estimation window (120 trading sessions ending 11 sessions
before the event, by default), then compute abnormal returns in the event
window as

    AR_i,t = R_i,t - (alpha_i + beta_i * R_m,t)

and the cumulative abnormal return ``CAR = sum(AR)``. Aggregated category
statistics use a simple cross-sectional t-test:

    t = mean(CAR) / (std(CAR) / sqrt(n))

This is deliberately conservative and does not imply causality. See
docs/event_study.md for the derivation and limitations.
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from typing import Iterable, Sequence

import numpy as np
import pandas as pd
import statsmodels.api as sm

from .relevance import CATEGORY_LABELS

DEFAULT_WINDOWS: tuple[int, ...] = (1, 5)
ESTIMATION_DAYS = 120
ESTIMATION_GAP_DAYS = 11


@dataclass(frozen=True)
class CarResult:
    """One event/window observation."""

    event_date: date
    window: str
    car: float
    alpha: float
    beta: float
    estimation_observations: int


def _prepare_series(prices: pd.Series) -> pd.Series:
    series = prices.copy()
    series.index = pd.to_datetime(series.index)
    series = series[~series.index.duplicated(keep="last")].sort_index()
    return series.dropna()


def compute_car(
    stock_prices: pd.Series,
    market_prices: pd.Series,
    event_date: date,
    window_end: int,
    *,
    estimation_days: int = ESTIMATION_DAYS,
    gap_days: int = ESTIMATION_GAP_DAYS,
) -> CarResult | None:
    """Compute the CAR for one event, or ``None`` when data is insufficient."""
    stock = _prepare_series(stock_prices)
    market = _prepare_series(market_prices)
    if len(stock) < 30 or len(market) < 30:
        return None

    stock_returns = stock.pct_change().dropna()
    market_returns = market.pct_change().dropna()
    common_index = stock_returns.index.intersection(market_returns.index)
    if len(common_index) < estimation_days + gap_days + window_end + 1:
        return None

    returns = pd.concat(
        [stock_returns.loc[common_index], market_returns.loc[common_index]],
        axis=1,
    ).dropna()
    returns.columns = ["stock", "market"]
    if len(returns) < estimation_days + gap_days + window_end + 1:
        return None

    event_timestamp = pd.Timestamp(event_date)
    position = int(returns.index.searchsorted(event_timestamp))
    if position >= len(returns):
        return None

    # Estimation window: 120 sessions ending 11 sessions before the event.
    # ``iloc`` end is exclusive, so add one to include session ``position - gap``.
    estimation_end = position - gap_days + 1
    estimation_start = estimation_end - estimation_days
    if estimation_start < 0:
        return None
    window_positions = range(position, position + window_end + 1)
    if window_positions[-1] >= len(returns):
        return None

    estimation = returns.iloc[estimation_start:estimation_end]
    if len(estimation) < max(30, estimation_days // 2):
        return None
    model = sm.OLS(
        estimation["stock"].to_numpy(),
        sm.add_constant(estimation["market"].to_numpy()),
    ).fit()
    alpha = float(model.params[0])
    beta = float(model.params[1])

    window = returns.iloc[position : position + window_end + 1]
    abnormal = window["stock"] - (alpha + beta * window["market"])
    car = float(abnormal.sum())
    return CarResult(
        event_date=returns.index[position].date(),
        window=f"0,+{window_end}",
        car=car,
        alpha=alpha,
        beta=beta,
        estimation_observations=len(estimation),
    )


def _summary(values: Sequence[float]) -> dict:
    array = np.asarray(list(values), dtype=float)
    count = int(array.size)
    if count == 0:
        return {
            "n": 0,
            "mean_car": None,
            "median_car": None,
            "t_stat": None,
            "significant": False,
        }
    mean = float(array.mean())
    median = float(np.median(array))
    t_stat: float | None = None
    if count > 1:
        std = float(array.std(ddof=1))
        if std > 0 and math.isfinite(std):
            t_stat = mean / (std / math.sqrt(count))
    significant = bool(t_stat is not None and abs(t_stat) >= 1.96 and count >= 3)
    return {
        "n": count,
        "mean_car": mean,
        "median_car": median,
        "t_stat": t_stat,
        "significant": significant,
    }


def impact_by_category(
    events: Iterable,
    stock_prices: pd.Series,
    market_prices: pd.Series,
    *,
    min_relevance: float = 0.4,
    windows: Sequence[int] = DEFAULT_WINDOWS,
) -> list[dict]:
    """Aggregate CAR statistics by event category.

    ``events`` items need ``category``, ``relevance`` and ``published_at``.
    The result is JSON-friendly and matches ``CategoryImpactOut``.
    """
    grouped: dict[str, dict[int, list[float]]] = defaultdict(lambda: defaultdict(list))
    event_counts: dict[str, int] = defaultdict(int)

    for event in events:
        relevance = float(getattr(event, "relevance", 0.0) or 0.0)
        if relevance < min_relevance:
            continue
        published = getattr(event, "published_at", None)
        if isinstance(published, datetime):
            event_day = published.date()
        elif isinstance(published, date):
            event_day = published
        else:
            continue
        category = str(getattr(event, "category", "outros") or "outros")
        if category not in CATEGORY_LABELS:
            category = "outros"
        event_counts[category] += 1
        for window_end in windows:
            result = compute_car(stock_prices, market_prices, event_day, window_end)
            if result is not None:
                grouped[category][window_end].append(result.car)

    ordered = [category for category in CATEGORY_LABELS if category in event_counts]
    results: list[dict] = []
    for category in ordered:
        window_results = []
        for window_end in windows:
            summary = _summary(grouped[category].get(window_end, []))
            window_results.append({"window": f"0,+{window_end}", **summary})
        results.append(
            {
                "category": category,
                "label": CATEGORY_LABELS[category],
                "n_events": event_counts[category],
                "windows": window_results,
            }
        )
    return results
