"""Embedding backends behind one interface."""

from __future__ import annotations

import hashlib
import itertools
import re
from abc import ABC, abstractmethod
from functools import lru_cache

import numpy as np

from app.config import get_settings

_TOKEN = re.compile(r"[a-z0-9]+")


class Embedder(ABC):
    name: str
    dim: int

    @abstractmethod
    def embed(self, texts: list[str]) -> np.ndarray:
        """Return an (n, dim) array of L2-normalised vectors."""


class HashingEmbedder(Embedder):
    """Feature-hashed bag of unigrams and bigrams with signed hashing.

    Deterministic and dependency-free. It captures lexical overlap only; use the
    sentence-transformers backend for semantic similarity.
    """

    def __init__(self, dim: int) -> None:
        self.dim = dim
        self.name = f"hashing-{dim}"

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float64)
        for row, text in enumerate(texts):
            tokens = _TOKEN.findall(text.lower())
            grams = tokens + [f"{a}_{b}" for a, b in itertools.pairwise(tokens)]
            for gram in grams:
                digest = hashlib.blake2b(gram.encode(), digest_size=8).digest()
                index = int.from_bytes(digest[:4], "big") % self.dim
                sign = 1.0 if digest[4] & 1 else -1.0
                out[row, index] += sign
            norm = np.linalg.norm(out[row])
            if norm > 0:
                out[row] /= norm
        return out


class SentenceTransformerEmbedder(Embedder):
    """Optional backend. Requires the `embeddings` extra (sentence-transformers, torch)."""

    def __init__(self, model_name: str, dim: int) -> None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as exc:
            raise RuntimeError(
                "AEGIS_EMBEDDING_PROVIDER=sentence-transformers requires `pip install -e '.[embeddings]'`"
            ) from exc
        self._model = SentenceTransformer(model_name)
        actual = self._model.get_sentence_embedding_dimension()
        if actual != dim:
            raise RuntimeError(f"{model_name} produces {actual}-d vectors; AEGIS_EMBEDDING_DIM={dim}")
        self.name, self.dim = model_name, dim

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self._model.encode(texts, normalize_embeddings=True), dtype=np.float64)


@lru_cache
def get_embedder() -> Embedder:
    settings = get_settings()
    if settings.embedding_provider == "sentence-transformers":
        return SentenceTransformerEmbedder(settings.embedding_model, settings.embedding_dim)
    return HashingEmbedder(settings.embedding_dim)
