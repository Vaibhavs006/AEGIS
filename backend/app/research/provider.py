"""Pluggable research providers. Results carry provenance; nothing is invented."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

from app.database.base import utcnow
from app.memory.embeddings import get_embedder


@dataclass(frozen=True)
class RetrievedDocument:
    id: str
    title: str
    citation: str
    summary: str
    quality: float
    techniques: list[str]
    claims: list[dict[str, Any]]
    score: float
    provider: str
    url: str | None
    retrieved_at: datetime = field(default_factory=utcnow)

    def as_context(self) -> dict[str, Any]:
        data = asdict(self)
        data["retrieved_at"] = self.retrieved_at.isoformat()
        return data


class ResearchProvider(ABC):
    name: str
    external: bool  # external providers leave the machine and need explicit approval

    @abstractmethod
    def search(self, query: str, k: int) -> list[RetrievedDocument]: ...


class LocalKnowledgeBase(ResearchProvider):
    """Embedding search over the bundled knowledge base (app/research/kb.json)."""

    name = "local_kb"
    external = False

    def __init__(self, path: Path | None = None) -> None:
        path = path or Path(__file__).with_name("kb.json")
        self._docs: list[dict[str, Any]] = json.loads(path.read_text())["documents"]
        texts = [f"{d['title']}. {d['summary']} {' '.join(d['techniques'])}".replace("_", " ") for d in self._docs]
        self._matrix = get_embedder().embed(texts)

    def search(self, query: str, k: int) -> list[RetrievedDocument]:
        vector = get_embedder().embed([query])[0]
        similarity = self._matrix @ vector
        order = np.argsort(-similarity, kind="stable")[:k]
        top = float(similarity[order[0]]) if len(order) else 1.0
        results = []
        for index in order:
            doc = self._docs[int(index)]
            # Relevance is similarity relative to the best match, in [0, 1].
            score = float(max(similarity[index], 0.0) / top) if top > 0 else 0.0
            results.append(
                RetrievedDocument(
                    id=doc["id"],
                    title=doc["title"],
                    citation=doc["citation"],
                    summary=doc["summary"],
                    quality=doc["quality"],
                    techniques=doc["techniques"],
                    claims=doc["claims"],
                    score=round(score, 4),
                    provider=self.name,
                    url=None,
                )
            )
        return results


@lru_cache
def get_research_provider(name: str = "local_kb") -> ResearchProvider:
    if name == "local_kb":
        return LocalKnowledgeBase()
    raise ValueError(f"research provider '{name}' is not configured; implement ResearchProvider and register it here")
