from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

from app.services import gdelt


class _FakeResponse:
    status_code = 200
    text = ""

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, list]:
        return {"articles": []}


class _RateLimitedResponse:
    status_code = 429
    text = ""
    headers = {"Retry-After": "30"}

    def json(self) -> dict[str, list]:
        return {"articles": []}


def test_fetch_articles_serialises_whole_network_exchange(monkeypatch):
    """Concurrent collectors must never have two GDELT requests in flight."""
    active = 0
    max_active = 0
    calls = 0
    guard = threading.Lock()
    start = threading.Barrier(2)

    def fake_get(*_args, **_kwargs):
        nonlocal active, max_active, calls
        with guard:
            active += 1
            calls += 1
            max_active = max(max_active, active)
        time.sleep(0.1)
        with guard:
            active -= 1
        return _FakeResponse()

    monkeypatch.setattr(gdelt, "_SESSION", SimpleNamespace(get=fake_get))
    monkeypatch.setattr(gdelt, "_throttle", lambda: None)

    def fetch(query: str):
        start.wait(timeout=2)
        return gdelt.fetch_articles(query, max_records=5)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(fetch, ["unit-test-gdelt-a", "unit-test-gdelt-b"]))

    assert results == [[], []]
    assert calls == 2
    assert max_active == 1


def test_rate_limit_opens_cooldown_for_following_queries(monkeypatch):
    """A 429 must stop later companies from immediately hitting the limit too."""
    calls = 0

    def fake_get(*_args, **_kwargs):
        nonlocal calls
        calls += 1
        return _RateLimitedResponse()

    monkeypatch.setattr(gdelt, "_SESSION", SimpleNamespace(get=fake_get))
    monkeypatch.setattr(gdelt, "_throttle", lambda: None)
    monkeypatch.setattr(gdelt, "_COOLDOWN_UNTIL", 0.0)

    first, first_status = gdelt.fetch_articles_with_status(
        "unit-test-cooldown-a", max_records=5
    )
    second, second_status = gdelt.fetch_articles_with_status(
        "unit-test-cooldown-b", max_records=5
    )

    assert first == []
    assert second == []
    assert first_status.rate_limited is True
    assert second_status.rate_limited is True
    assert second_status.cooldown_until is not None
    assert calls == 1
