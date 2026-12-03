"""Financial sentiment with FinBERT and a lightweight fallback.

FinBERT (``ProsusAI/finbert``) is loaded once, lazily, on the first request.
It needs roughly 400-500 MB of RAM and, on CPU, about 10-50 ms per short
headline after warm-up (the first call includes model loading). Batch calls are
used when ingesting many articles.

If ``transformers``/``torch`` are not installed, or the model cannot be
downloaded, the service silently falls back to a small financial lexicon so
that news ingestion never breaks. Set ``SENTIMENT_BACKEND=finbert`` to make a
missing model visible in the logs, or ``lexicon`` to skip ML entirely.
"""

from __future__ import annotations

import importlib.util
import logging
import re
import threading
from dataclasses import dataclass
from functools import lru_cache
from typing import Sequence

from ..config import settings

LOGGER = logging.getLogger(__name__)

LABELS = ("positive", "negative", "neutral")

_POSITIVE_WORDS = frozenset(
    {
        "beat",
        "beats",
        "bullish",
        "breakthrough",
        "buyback",
        "dividend",
        "gain",
        "gains",
        "grew",
        "growth",
        "high",
        "higher",
        "outperform",
        "partnership",
        "profit",
        "profits",
        "rally",
        "record",
        "rise",
        "rises",
        "strong",
        "surge",
        "surges",
        "upgrade",
        "upgraded",
        "win",
        "wins",
        "approval",
        "approvals",
        "approved",
        "approves",
        "beat",
        "beats",
        "boost",
        "boosts",
        "demand",
        "debuts",
        "expands",
        "expansion",
        "grows",
        "launch",
        "launches",
        "raises",
        "raised",
        "accelerates",
        "bullish",
        "deal",
        "deals",
        "crescimento",
        "forte",
        "ganho",
        "ganhos",
        "lucro",
        "lucros",
        "melhora",
        "parceria",
        "positiva",
        "positivo",
        "recorde",
        "sobe",
        "subida",
        "aprovação",
    }
)

_NEGATIVE_WORDS = frozenset(
    {
        "antitrust",
        "ban",
        "banned",
        "bearish",
        "cut",
        "cuts",
        "decline",
        "declines",
        "delay",
        "delays",
        "downgrade",
        "drop",
        "drops",
        "fall",
        "falls",
        "fine",
        "fined",
        "investigation",
        "lawsuit",
        "layoffs",
        "loss",
        "losses",
        "miss",
        "misses",
        "plunge",
        "probe",
        "recall",
        "risk",
        "risks",
        "sanctions",
        "selloff",
        "shortage",
        "strike",
        "warning",
        "warns",
        "weak",
        "accused",
        "accuses",
        "allegation",
        "allegations",
        "alleged",
        "alleges",
        "controversy",
        "criticised",
        "criticized",
        "criticism",
        "denies",
        "deny",
        "evasive",
        "frustrated",
        "scrutiny",
        "smuggling",
        "spying",
        "spy",
        "subpoena",
        "subpoenas",
        "secrets",
        "fears",
        "restrictions",
        "curbs",
        "willful",
        "tariffs",
        "atraso",
        "aviso",
        "cai",
        "corte",
        "escassez",
        "fraco",
        "investigação",
        "multa",
        "prejuízo",
        "prejuízos",
        "proibição",
        "queda",
        "risco",
        "sanções",
    }
)

_NEGATIONS = frozenset({"no", "not", "never", "without", "sem", "não", "nao"})


@dataclass(frozen=True)
class SentimentResult:
    label: str
    score: float
    engine: str


class SentimentAnalyzer:
    """Stateful classifier that loads FinBERT at most once."""

    def __init__(self) -> None:
        self._pipeline = None
        self._load_attempted = False
        self._load_lock = threading.Lock()
        self._engine = "lexicon"

    @property
    def engine_name(self) -> str:
        return self._engine

    def _load_finbert(self) -> bool:
        if self._load_attempted:
            return self._pipeline is not None
        with self._load_lock:
            if self._load_attempted:
                return self._pipeline is not None
            self._load_attempted = True
            if settings.sentiment_backend == "lexicon":
                LOGGER.info("Sentiment backend forced to lexicon")
                return False
            if importlib.util.find_spec("transformers") is None or importlib.util.find_spec("torch") is None:
                LOGGER.warning(
                    "transformers/torch not installed; using the lexicon sentiment fallback. "
                    "Install requirements-ml.txt to enable FinBERT."
                )
                return False
            try:
                from transformers import pipeline

                LOGGER.info("Loading FinBERT model %s (this can take a while)", settings.finbert_model)
                self._pipeline = pipeline(
                    "text-classification",
                    model=settings.finbert_model,
                    tokenizer=settings.finbert_model,
                    top_k=None,
                    device=-1,
                )
                self._engine = "finbert"
                LOGGER.info("FinBERT loaded successfully")
                return True
            except Exception as exc:  # pragma: no cover - depends on model download
                LOGGER.warning("Could not load FinBERT (%s); using lexicon fallback", exc)
                self._pipeline = None
                self._engine = "lexicon"
                return False

    def _lexicon(self, text: str) -> SentimentResult:
        tokens = re.findall(r"[a-zà-ÿ0-9']+", (text or "").lower())
        positive_hits = 0
        negative_hits = 0
        for index, token in enumerate(tokens):
            if token in _POSITIVE_WORDS:
                polarity = 1
            elif token in _NEGATIVE_WORDS:
                polarity = -1
            else:
                continue
            # Flip polarity for simple negations close to the word.
            window = tokens[max(0, index - 2) : index]
            if any(previous in _NEGATIONS for previous in window):
                polarity *= -1
            if polarity > 0:
                positive_hits += 1
            else:
                negative_hits += 1

        if positive_hits == negative_hits:
            return SentimentResult("neutral", 0.5, "lexicon")
        if positive_hits > negative_hits:
            strength = positive_hits - negative_hits
            return SentimentResult("positive", min(0.95, 0.55 + 0.1 * strength), "lexicon")
        strength = negative_hits - positive_hits
        return SentimentResult("negative", min(0.95, 0.55 + 0.1 * strength), "lexicon")

    @staticmethod
    def _normalise_output(output) -> tuple[str, float]:
        scores = output
        if isinstance(scores, list) and scores and isinstance(scores[0], list):
            scores = scores[0]
        if not isinstance(scores, list):
            scores = [scores]
        best_label = "neutral"
        best_score = -1.0
        for item in scores:
            if not isinstance(item, dict):
                continue
            label = str(item.get("label", "")).lower()
            if label not in LABELS:
                if "pos" in label:
                    label = "positive"
                elif "neg" in label:
                    label = "negative"
                else:
                    label = "neutral"
            score = float(item.get("score", 0.0))
            if score > best_score:
                best_label, best_score = label, score
        if best_score < 0:
            return "neutral", 0.5
        return best_label, round(best_score, 4)

    def _finbert_one(self, text: str) -> SentimentResult:
        output = self._pipeline(
            text[:2000],
            truncation=True,
            max_length=512,
            top_k=None,
        )
        label, score = self._normalise_output(output)
        return SentimentResult(label, score, "finbert")

    def classify(self, text: str) -> SentimentResult:
        if self._load_finbert():
            try:
                return self._finbert_one(text)
            except Exception as exc:  # pragma: no cover - model/runtime edge case
                LOGGER.warning("FinBERT inference failed (%s); using lexicon for this item", exc)
        return self._lexicon(text)

    def classify_batch(self, texts: Sequence[str]) -> list[SentimentResult]:
        cleaned = [(text or "").strip() for text in texts]
        if not cleaned:
            return []
        if self._load_finbert():
            try:
                outputs = self._pipeline(
                    [text[:2000] for text in cleaned],
                    batch_size=8,
                    truncation=True,
                    max_length=512,
                    top_k=None,
                )
                if len(outputs) != len(cleaned):
                    raise RuntimeError("unexpected FinBERT batch size")
                return [
                    SentimentResult(*self._normalise_output(output), "finbert")
                    for output in outputs
                ]
            except Exception as exc:  # pragma: no cover - model/runtime edge case
                LOGGER.warning("FinBERT batch failed (%s); falling back to lexicon", exc)
        return [self._lexicon(text) for text in cleaned]


@lru_cache
def get_analyzer() -> SentimentAnalyzer:
    """Return the process-wide analyzer (model loaded only when needed)."""
    return SentimentAnalyzer()
