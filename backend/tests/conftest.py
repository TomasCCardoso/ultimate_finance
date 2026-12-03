"""Pytest fixtures with an isolated SQLite database and deterministic NLP mode."""

from __future__ import annotations

import os
from pathlib import Path

TEST_DB_PATH = Path(__file__).resolve().parent / "test_globo_invest.db"

os.environ["DATABASE_URL"] = f"sqlite:///{TEST_DB_PATH.as_posix()}"
os.environ["ENABLE_SCHEDULER"] = "false"
os.environ["SENTIMENT_BACKEND"] = "lexicon"
os.environ["GDELT_MIN_INTERVAL_SECONDS"] = "1"
os.environ["FRONTEND_DIR"] = str(Path(__file__).resolve().parents[2] / "frontend")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.seed import seed  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _cleanup_test_database():
    yield
    engine.dispose()
    TEST_DB_PATH.unlink(missing_ok=True)


@pytest.fixture()
def client():
    """Fresh schema + curated seed for each test, wrapped in the real lifespan."""
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as session:
        seed(session)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def session():
    """Database session for tests that insert fixtures directly."""
    with SessionLocal() as db:
        yield db
