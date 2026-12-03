from __future__ import annotations


def test_frontend_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "ÓRBITA" in response.text


def test_list_companies_returns_tracked_seed(client):
    response = client.get("/api/companies")
    assert response.status_code == 200
    payload = response.json()
    assert [company["ticker"] for company in payload] == ["NVDA", "AAPL"]
    assert all(company["name"] for company in payload)


def test_company_detail_includes_locations(client):
    response = client.get("/api/companies/NVDA")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ticker"] == "NVDA"
    assert len(payload["locations"]) >= 6
    kinds = {location["kind"] for location in payload["locations"]}
    assert {"headquarters", "fab", "supplier", "market"} <= kinds
    tsmc = next(location for location in payload["locations"] if "TSMC" in location["name"])
    assert tsmc["country"] == "Taiwan"


def test_company_locations_endpoint(client):
    response = client.get("/api/companies/AAPL/locations")
    assert response.status_code == 200
    locations = response.json()
    assert any(location["kind"] == "assembly" for location in locations)
    assert all(-90 <= location["lat"] <= 90 for location in locations)


def test_missing_company_returns_404(client):
    response = client.get("/api/companies/XXXX")
    assert response.status_code == 404


def test_add_company_from_catalog(client):
    response = client.post("/api/companies", json={"ticker": "TSM", "use_catalog": True})
    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["ticker"] == "TSM"
    assert len(payload["locations"]) >= 3
    assert any(location["kind"] == "headquarters" for location in payload["locations"])

    duplicate = client.post("/api/companies", json={"ticker": "TSM"})
    assert duplicate.status_code == 409

    companies = client.get("/api/companies").json()
    assert "TSM" in {company["ticker"] for company in companies}


def test_add_company_requires_metadata_without_catalog(client):
    response = client.post(
        "/api/companies",
        json={"ticker": "PRIVATE", "use_catalog": False},
    )
    assert response.status_code == 422


def test_related_companies_and_suggestions(client):
    related = client.get("/api/companies/NVDA/related")
    assert related.status_code == 200
    items = related.json()["items"]
    tickers = {item["ticker"] for item in items}
    assert {"TSM", "AMD", "ASML"} <= tickers
    tsm = next(item for item in items if item["ticker"] == "TSM")
    assert tsm["relation_type"] == "supplier"
    assert tsm["tracked"] is False
    assert "Taiwan" in tsm["common_locations"]
    assert tsm["correlation_12m"] is None

    suggestions = client.get("/api/companies/NVDA/suggestions")
    assert suggestions.status_code == 200
    suggestion_items = suggestions.json()["items"]
    assert suggestion_items
    assert all(item["tracked"] is False for item in suggestion_items)
    assert all(0 <= item["score"] <= 1 for item in suggestion_items)


def test_company_sentiment_without_events(client):
    response = client.get("/api/companies/NVDA/sentiment")
    assert response.status_code == 200
    payload = response.json()
    assert payload["ticker"] == "NVDA"
    assert {window["window"] for window in payload["windows"]} == {"24h", "7d"}
    assert all(window["count"] == 0 for window in payload["windows"])
