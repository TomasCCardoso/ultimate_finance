"""Source-independent article representation."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(slots=True)
class RawArticle:
    """A news item before enrichment with location, category and sentiment."""

    title: str
    url: str
    source: str
    published_at: datetime
    summary: str = ""
    language: str = "en"
    country_hint: str | None = None
    extra: dict[str, str] = field(default_factory=dict)
