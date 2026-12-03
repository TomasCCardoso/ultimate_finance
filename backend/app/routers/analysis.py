"""Event-study endpoint: abnormal returns around relevant news."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import settings
from ..db import get_db
from ..models import Company, Event, PriceBar
from ..schemas import ImpactResponse
from ..services import prices
from ..services.event_study import DEFAULT_WINDOWS, impact_by_category
from ..services.prices import PriceDataError

router = APIRouter(prefix="/api/analysis", tags=["analysis"])

LIMITATIONS = [
    "Amostra pequena: as estimativas por categoria podem assentar em poucos eventos e não ser estatisticamente robustas.",
    "Eventos sobrepostos: notícias próximas partilham janelas de preço e podem contaminar os resultados.",
    "Correlação não é causalidade: um movimento anormal coincidente não prova que a notícia o causou.",
    "Parte da informação pode já estar refletida no preço antes da publicação (rumores, expectativas e cobertura anterior).",
    "O modelo de mercado resume a relação média com o índice e não capta todos os fatores específicos da empresa.",
    "Os preços vêm do yfinance em frequência diária e podem ter atrasos, faltas ou ajustes retroativos.",
]


@router.get("/{ticker}/impact", response_model=ImpactResponse)
def get_impact(
    ticker: str,
    benchmark: str = Query(default=settings.benchmark_ticker, min_length=1, max_length=24),
    min_relevance: float = Query(default=0.4, ge=0.0, le=1.0),
    db: Session = Depends(get_db),
) -> ImpactResponse:
    """Return mean CAR and cross-sectional t-statistics by event category."""
    company = db.scalar(select(Company).where(Company.ticker == ticker.upper()))
    if company is None:
        raise HTTPException(status_code=404, detail=f"Empresa {ticker.upper()} não encontrada")

    message: str | None = None
    cutoff = date.today() - timedelta(days=prices.DEFAULT_HISTORY_DAYS)

    def load_stock_bars() -> list[PriceBar]:
        return list(
            db.scalars(
                select(PriceBar)
                .where(PriceBar.company_id == company.id, PriceBar.date >= cutoff)
                .order_by(PriceBar.date)
            ).all()
        )

    bars = load_stock_bars()
    # Do not download yfinance on every impact request. The analysis only needs
    # recent daily bars, so refresh when the local cache is missing or stale.
    if not bars or bars[-1].date < date.today() - timedelta(days=4):
        try:
            prices.refresh_company_prices(db, company)
        except PriceDataError as exc:
            message = f"Não foi possível atualizar todos os preços: {exc}"
        bars = load_stock_bars()

    try:
        benchmark_bars = prices.get_benchmark_bars(db, benchmark, cutoff)
    except PriceDataError as exc:
        benchmark_bars = []
        message = f"Benchmark {benchmark} indisponível: {exc}"

    events = list(
        db.scalars(
            select(Event)
            .where(
                Event.company_id == company.id,
                Event.published_at >= datetime.combine(cutoff, datetime.min.time()),
                Event.relevance >= min_relevance,
            )
            .order_by(Event.published_at)
            .limit(500)
        ).all()
    )

    if not bars or not benchmark_bars:
        return ImpactResponse(
            ticker=company.ticker,
            benchmark=benchmark,
            estimation_window="120 sessões, terminando 11 sessões antes do evento",
            event_windows=[f"0,+{window}" for window in DEFAULT_WINDOWS],
            generated_at=datetime.now(timezone.utc).replace(tzinfo=None),
            results=[],
            message=message or "Dados de preço insuficientes para estimar o modelo de mercado.",
            limitations=LIMITATIONS,
        )

    stock_series = pd.Series({bar.date: bar.close for bar in bars})
    market_series = pd.Series({bar.date: bar.close for bar in benchmark_bars})
    results = impact_by_category(
        events,
        stock_series,
        market_series,
        min_relevance=min_relevance,
    )
    if not events:
        message = (
            "Ainda não há eventos com relevância suficiente. "
            "Atualiza as notícias e volta a tentar dentro de alguns minutos."
        )
    elif not results:
        message = "Não foi possível calcular janelas completas para os eventos disponíveis."
    elif not any(
        window["n"] > 0 for row in results for window in row["windows"]
    ):
        message = (
            "Os eventos disponíveis são recentes: ainda não existem sessões de bolsa "
            "posteriores suficientes para calcular o CAR. Volta depois de +1 e +5 sessões."
        )
    return ImpactResponse(
        ticker=company.ticker,
        benchmark=benchmark,
        estimation_window="120 sessões, terminando 11 sessões antes do evento",
        event_windows=[f"0,+{window}" for window in DEFAULT_WINDOWS],
        generated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        results=results,
        message=message,
        limitations=LIMITATIONS,
    )
