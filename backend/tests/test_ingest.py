from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import Company, NewsSyncState
from app.services import ingest
from app.services.gdelt import FetchStatus


def _naive_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _sync_state(db, company: Company) -> NewsSyncState:
    state = db.scalar(
        select(NewsSyncState).where(NewsSyncState.company_id == company.id)
    )
    if state is None:
        state = NewsSyncState(company_id=company.id)
        db.add(state)
    return state


def test_refresh_all_news_rotates_and_persists_attempts(session, monkeypatch):
    companies = {
        company.ticker: company
        for company in session.scalars(select(Company)).all()
    }
    nvda = companies["NVDA"]
    aapl = companies["AAPL"]
    now = _naive_now()
    nvda_state = _sync_state(session, nvda)
    nvda_state.last_attempt_at = now - timedelta(hours=1)
    aapl_state = _sync_state(session, aapl)
    aapl_state.last_attempt_at = now - timedelta(hours=2)
    session.commit()

    calls: list[str] = []

    def fake_gdelt(company):
        calls.append(company.ticker)
        return [], FetchStatus()

    monkeypatch.setattr(ingest.gdelt, "fetch_company_articles", fake_gdelt)
    monkeypatch.setattr(ingest.finnhub, "fetch_company_articles", lambda _company: [])

    result = ingest.refresh_all_news(session)

    assert calls == ["NVDA", "AAPL"]
    assert result == {"AAPL": 0, "NVDA": 0}
    assert nvda_state.last_attempt_at is not None
    assert nvda_state.last_attempt_at > now - timedelta(minutes=5)

    calls.clear()
    ingest.refresh_all_news(session)
    assert calls == ["AAPL", "NVDA"]


def test_persisted_cooldown_skips_gdelt_request(session, monkeypatch):
    company = session.scalar(select(Company).where(Company.ticker == "NVDA"))
    assert company is not None
    now = _naive_now()
    state = _sync_state(session, company)
    state.last_attempt_at = now - timedelta(minutes=5)
    state.last_success_at = now - timedelta(hours=1)
    state.cooldown_until = now + timedelta(minutes=20)
    state.consecutive_failures = 1
    state.last_error = "HTTP 429"
    session.commit()

    def unexpected_gdelt(_company):
        raise AssertionError("GDELT must not be called during cooldown")

    monkeypatch.setattr(ingest.gdelt, "fetch_company_articles", unexpected_gdelt)
    monkeypatch.setattr(ingest.finnhub, "fetch_company_articles", lambda _company: [])

    assert ingest.refresh_company_news(session, company) == 0
    assert state.last_success_at is not None
    assert state.cooldown_until is not None
    assert state.cooldown_until > now