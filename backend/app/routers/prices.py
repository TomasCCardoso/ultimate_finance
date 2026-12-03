"""Price endpoints backed by yfinance and the local price cache."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Company
from ..schemas import LatestPriceOut, PriceBarOut, PriceHistoryOut, RangeName
from ..services import prices

router = APIRouter(prefix="/api/prices", tags=["prices"])


def _company_or_404(db: Session, ticker: str) -> Company:
    company = db.scalar(select(Company).where(Company.ticker == ticker.upper()))
    if company is None:
        raise HTTPException(status_code=404, detail=f"Empresa {ticker.upper()} não encontrada")
    return company


@router.get("/{ticker}", response_model=PriceHistoryOut)
def get_price_history(
    ticker: str,
    range_: RangeName = Query(default="3m", alias="range"),
    db: Session = Depends(get_db),
) -> PriceHistoryOut:
    """Daily OHLCV bars for the selected range."""
    company = _company_or_404(db, ticker)
    bars, error = prices.get_history(db, company, range_)
    return PriceHistoryOut(
        ticker=company.ticker,
        range=range_,
        bars=[PriceBarOut.model_validate(bar) for bar in bars],
        delayed=True,
        source="yfinance",
        error=error,
    )


@router.get("/{ticker}/latest", response_model=LatestPriceOut)
def get_latest_price(ticker: str, db: Session = Depends(get_db)) -> LatestPriceOut:
    """Latest quote (delayed) with daily change in value and percent."""
    company = _company_or_404(db, ticker)
    return LatestPriceOut(**prices.get_latest_quote(db, company))
