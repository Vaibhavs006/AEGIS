"""Organisational memory: write with deduplication and versioning, retrieve with scoring."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

import numpy as np
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from app.database import models as m
from app.database.base import utcnow
from app.memory.embeddings import get_embedder
from app.schemas.enums import MemoryKind, MemoryStatus

# Retrieval score = weighted sum of the components below (weights sum to 1).
W_SIMILARITY = 0.6
W_SOURCE_QUALITY = 0.2
W_RECENCY = 0.1
W_PROJECT = 0.1
RECENCY_HALF_LIFE_DAYS = 90.0
# Items of the same kind and logical key are versions of one another.
DEFAULT_TTL_DAYS: dict[str, int | None] = {
    MemoryKind.EPISODIC: 365,
    MemoryKind.SEMANTIC: None,
    MemoryKind.PROCEDURAL: None,
    MemoryKind.PERFORMANCE: 180,
}
CANDIDATE_LIMIT = 500


@dataclass(frozen=True)
class WriteResult:
    item: m.MemoryItem
    action: str  # created | deduplicated | superseded


@dataclass(frozen=True)
class Hit:
    item: m.MemoryItem
    score: float
    similarity: float


def _hash(kind: str, content: str) -> str:
    return hashlib.sha256(f"{kind}\n{content.strip()}".encode()).hexdigest()


def write(
    session: Session,
    *,
    kind: MemoryKind,
    title: str,
    content: str,
    key: str | None = None,
    meta: dict[str, Any] | None = None,
    tags: list[str] | None = None,
    project_id: uuid.UUID | None = None,
    workflow_id: uuid.UUID | None = None,
    source: str = "workflow",
    source_quality: float = 0.5,
) -> WriteResult:
    """Store a memory item.

    Identical content is deduplicated. An item with the same kind and `key` supersedes the
    previous version, which is archived rather than deleted.
    """
    content_hash = _hash(kind, content)
    duplicate = session.scalar(
        select(m.MemoryItem).where(
            m.MemoryItem.content_hash == content_hash, m.MemoryItem.status == MemoryStatus.ACTIVE
        )
    )
    if duplicate is not None:
        duplicate.access_count += 1
        return WriteResult(duplicate, "deduplicated")
    meta = dict(meta or {})
    previous = None
    if key is not None:
        meta["key"] = key
        candidates = session.scalars(
            select(m.MemoryItem).where(m.MemoryItem.kind == kind, m.MemoryItem.status == MemoryStatus.ACTIVE)
        )
        previous = next((c for c in candidates if c.meta.get("key") == key), None)
    embedder = get_embedder()
    ttl = DEFAULT_TTL_DAYS[kind]
    item = m.MemoryItem(
        kind=kind,
        title=title[:300],
        content=content,
        meta=meta,
        tags=sorted(set(tags or [])),
        project_id=project_id,
        workflow_id=workflow_id,
        embedding=embedder.embed([f"{title}\n{content}"])[0].tolist(),
        embedder=embedder.name,
        content_hash=content_hash,
        version=(previous.version + 1) if previous else 1,
        supersedes_id=previous.id if previous else None,
        source=source,
        source_quality=source_quality,
        expires_at=utcnow() + timedelta(days=ttl) if ttl else None,
    )
    if previous is not None:
        previous.status = MemoryStatus.ARCHIVED
    session.add(item)
    session.flush()
    return WriteResult(item, "superseded" if previous else "created")


def search(
    session: Session,
    query: str,
    *,
    kinds: list[MemoryKind] | None = None,
    k: int = 5,
    project_id: uuid.UUID | None = None,
    tags: list[str] | None = None,
    min_quality: float = 0.0,
    meta_filter: dict[str, Any] | None = None,
    touch: bool = True,
) -> list[Hit]:
    """Similarity retrieval with metadata filters, re-ranked by quality, recency and project."""
    embedder = get_embedder()
    vector = embedder.embed([query])[0]
    stmt = select(m.MemoryItem).where(
        m.MemoryItem.status == MemoryStatus.ACTIVE,
        m.MemoryItem.source_quality >= min_quality,
        m.MemoryItem.embedder == embedder.name,
    )
    if kinds:
        stmt = stmt.where(m.MemoryItem.kind.in_(kinds))
    if session.get_bind().dialect.name == "postgresql":
        # pgvector cosine distance narrows the candidate set in the database.
        distance = text("memory_items.embedding <=> CAST(:query_vector AS vector)")
        stmt = stmt.order_by(distance).limit(max(k * 10, 50)).params(query_vector=str(vector.tolist()))
    else:
        stmt = stmt.order_by(m.MemoryItem.created_at.desc()).limit(CANDIDATE_LIMIT)
    now = utcnow()
    hits: list[Hit] = []
    for item in session.scalars(stmt):
        if item.embedding is None:
            continue
        if tags and not set(tags) & set(item.tags):
            continue
        if meta_filter and any(item.meta.get(key) != val for key, val in meta_filter.items()):
            continue
        similarity = float(np.dot(vector, np.asarray(item.embedding)))
        age_days = max(0.0, (now - item.created_at).total_seconds() / 86400)
        recency = 0.5 ** (age_days / RECENCY_HALF_LIFE_DAYS)
        same_project = 1.0 if project_id is not None and item.project_id == project_id else 0.0
        score = (
            W_SIMILARITY * max(similarity, 0.0)
            + W_SOURCE_QUALITY * item.source_quality
            + W_RECENCY * recency
            + W_PROJECT * same_project
        )
        hits.append(Hit(item, score, similarity))
    hits.sort(key=lambda h: (-h.score, str(h.item.id)))
    hits = hits[:k]
    if touch:
        for hit in hits:
            hit.item.access_count += 1
    return hits


def archive_expired(session: Session) -> int:
    """Archive items past their expiry. Returns the number archived."""
    result = session.execute(
        update(m.MemoryItem)
        .where(m.MemoryItem.status == MemoryStatus.ACTIVE, m.MemoryItem.expires_at < utcnow())
        .values(status=MemoryStatus.ARCHIVED)
    )
    return int(result.rowcount or 0)
