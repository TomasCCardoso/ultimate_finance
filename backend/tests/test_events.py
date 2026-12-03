from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import Company, Event, NewsSyncState


def _naive_utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _insert_event(session, *, title: str, category: str, age_hours: int, dedupe: str) -> int:
    company = session.scalar(select(Company).where(Company.ticker == "NVDA"))
    assert company is not None
    published = _naive_utc_now() - timedelta(hours=age_hours)
    event = Event(
        company_id=company.id,
        title=title,
        summary="Resumo de teste.",
        url="https://example.com/news",
        source="example.com",
        published_at=published,
        lat=24.781,
        lon=121.003,
        country="Taiwan",
        sentiment_label="positive",
        sentiment_score=0.91,
        relevance=0.82,
        relevance_explanation="Sinalizado porque menciona NVDA e Taiwan.",
        category=category,
        language="en",
        location_inferred=False,
        dedupe_key=dedupe,
    )
    session.add(event)
    session.commit()
    session.refresh(event)
    return event.id


def test_event_list_and_filters(client, session):
    event_id = _insert_event(
        session,
        title="NVDA expands TSMC capacity in Taiwan",
        category="cadeia_abastecimento",
        age_hours=2,
        dedupe="event-test-1",
    )
    old_id = _insert_event(
        session,
        title="Old NVDA headline",
        category="tecnologia",
        age_hours=48,
        dedupe="event-test-2",
    )

    response = client.get("/api/events?ticker=NVDA&limit=10")
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 2
    assert payload["items"][0]["id"] == event_id
    assert payload["items"][0]["company_ticker"] == "NVDA"

    filtered = client.get("/api/events?ticker=NVDA&category=tecnologia")
    assert filtered.status_code == 200
    assert [item["id"] for item in filtered.json()["items"]] == [old_id]

    recent = client.get(
        "/api/events",
        params={"ticker": "NVDA", "from": (_naive_utc_now() - timedelta(hours=24)).isoformat()},
    )
    assert recent.status_code == 200
    assert [item["id"] for item in recent.json()["items"]] == [event_id]

    unknown_category = client.get("/api/events?category=nao_existe")
    assert unknown_category.status_code == 422


def test_event_detail_and_not_found(client, session):
    event_id = _insert_event(
        session,
        title="NVDA wins a new customer",
        category="resultados",
        age_hours=1,
        dedupe="event-detail",
    )
    response = client.get(f"/api/events/{event_id}")
    assert response.status_code == 200
    assert response.json()["relevance"] == 0.82
    assert "menciona NVDA" in response.json()["relevance_explanation"]
    assert client.get("/api/events/999999").status_code == 404


def test_feed_reports_stale_and_keeps_cached_events(client, session):
    event_id = _insert_event(
        session,
        title="Cached NVDA headline",
        category="tecnologia",
        age_hours=3,
        dedupe="event-stale-feed",
    )
    company = session.scalar(select(Company).where(Company.ticker == "NVDA"))
    assert company is not None
    now = _naive_utc_now()
    session.add(
        NewsSyncState(
            company_id=company.id,
            last_attempt_at=now,
            last_success_at=now - timedelta(hours=2),
            cooldown_until=now + timedelta(minutes=20),
            consecutive_failures=1,
            last_error="HTTP 429",
        )
    )
    session.commit()

    response = client.get("/api/events?ticker=NVDA")
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 1
    assert payload["items"][0]["id"] == event_id
    assert payload["feed"]["state"] == "rate_limited"
    assert payload["feed"]["stale"] is True
    assert payload["feed"]["last_success_at"] is not None


def test_health_endpoint(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["companies"] == 2
    assert payload["finnhub_configured"] is False
