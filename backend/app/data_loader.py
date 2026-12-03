"""Helpers for reading the curated companies/catalog JSON."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

DATA_PATH = Path(__file__).resolve().parent / "data" / "companies.json"


@lru_cache(maxsize=1)
def load_seed_data() -> dict[str, Any]:
    """Return the parsed JSON payload (cached for the process lifetime)."""
    return json.loads(DATA_PATH.read_text(encoding="utf-8"))


def tracked_companies() -> list[dict[str, Any]]:
    return list(load_seed_data().get("companies", []))


def catalog_entries() -> list[dict[str, Any]]:
    return list(load_seed_data().get("catalog", []))


@lru_cache(maxsize=1)
def catalog_by_ticker() -> dict[str, dict[str, Any]]:
    return {entry["ticker"].upper(): entry for entry in catalog_entries()}


def all_relations() -> list[dict[str, str]]:
    return list(load_seed_data().get("relations", []))
