"""Embedder and ChromaDB VectorStore abstractions."""

from __future__ import annotations

import hashlib
import math
import os
import re
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import chromadb

from app.config import Settings, get_settings
from app.search.chunking import TextChunk

_TOKEN_RE = re.compile(r"[a-z0-9]+")


class Embedder(ABC):
    """Interface for dense text embedding providers."""

    @property
    @abstractmethod
    def dimension(self) -> int:
        """Vector dimensionality."""

    @abstractmethod
    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Compute embedding vectors for a batch of passages."""

    def embed_query(self, query: str) -> list[float]:
        """Compute embedding vector for a search query."""
        return self.embed_texts([query])[0]


class DeterministicHashEmbedder(Embedder):
    """Fast, offline, deterministic feature-hashing embedder for tests and fallback."""

    def __init__(self, dim: int = 384) -> None:
        self._dim = dim

    @property
    def dimension(self) -> int:
        return self._dim

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self._dim
        tokens = _TOKEN_RE.findall(text.lower())
        if not tokens:
            return vec
        features = list(tokens) + [f"{tokens[i]}_{tokens[i + 1]}" for i in range(len(tokens) - 1)]
        for feat in features:
            digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
            val = int.from_bytes(digest, "little")
            idx = val % self._dim
            sign = 1.0 if ((val >> 1) & 1) == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(x * x for x in vec))
        if norm > 0.0:
            vec = [x / norm for x in vec]
        return vec

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(t) for t in texts]


class SentenceTransformerEmbedder(Embedder):
    """Local sentence-transformers embedder (lazy model load)."""

    def __init__(self, model_name: str = "all-MiniLM-L6-v2", dim: int = 384) -> None:
        self._model_name = model_name
        self._dim = dim
        self._model: Any = None

    @property
    def dimension(self) -> int:
        return self._dim

    def _load(self) -> Any:
        if self._model is None:
            os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
            os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self._model_name)
        return self._model

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._load()
        encoded = model.encode(texts, normalize_embeddings=True)
        return [[float(x) for x in row] for row in encoded]


class GeminiEmbedder(Embedder):
    """Gemini API embedder using gemini-embedding-001."""

    def __init__(
        self,
        api_key: str,
        model_name: str = "gemini-embedding-001",
        dim: int = 384,
    ) -> None:
        from google import genai

        self._client = genai.Client(api_key=api_key)
        self._model_name = model_name
        self._dim = dim

    @property
    def dimension(self) -> int:
        return self._dim

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        from google.genai import types

        res = self._client.models.embed_content(
            model=self._model_name,
            contents=texts,  # type: ignore[arg-type]
            config=types.EmbedContentConfig(output_dimensionality=self._dim),
        )
        embeddings = res.embeddings or []
        return [[float(x) for x in (emb.values or [])] for emb in embeddings]


@dataclass(frozen=True)
class VectorSearchMatch:
    """Single vector similarity hit from ChromaDB."""

    chroma_id: str
    document_id: str
    chunk_no: int
    page_no: int | None
    text: str
    distance: float


class VectorStore(ABC):
    """Interface for vector storage backends."""

    @abstractmethod
    def upsert_chunks(
        self,
        document_id: uuid.UUID,
        chunks: list[TextChunk],
        embeddings: list[list[float]],
    ) -> list[str]:
        """Store chunk vectors and return assigned vector IDs."""

    @abstractmethod
    def delete_document(self, document_id: uuid.UUID) -> None:
        """Delete all vectors belonging to document_id."""

    @abstractmethod
    def query(
        self,
        query_embedding: list[float],
        *,
        top_k: int = 20,
        document_ids: list[str] | None = None,
    ) -> list[VectorSearchMatch]:
        """Query top_k nearest chunks ordered by ascending cosine distance."""


class ChromaVectorStore(VectorStore):
    """ChromaDB persistent vector store replacing pgvector (ADR-003)."""

    def __init__(self, persist_dir: Path, collection_name: str = "invoice_chunks") -> None:
        persist_dir.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(persist_dir))
        self._collection = self._client.get_or_create_collection(
            name=collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    def delete_document(self, document_id: uuid.UUID) -> None:
        self._collection.delete(where={"document_id": str(document_id)})

    def upsert_chunks(
        self,
        document_id: uuid.UUID,
        chunks: list[TextChunk],
        embeddings: list[list[float]],
    ) -> list[str]:
        self.delete_document(document_id)
        if not chunks:
            return []
        ids = [f"{document_id}:{c.chunk_no}" for c in chunks]
        docs = [c.text for c in chunks]
        metas: list[dict[str, Any]] = [
            {
                "document_id": str(document_id),
                "chunk_no": c.chunk_no,
                "page_no": int(c.page_no or 0),
            }
            for c in chunks
        ]
        self._collection.upsert(
            ids=ids,
            embeddings=embeddings,  # type: ignore[arg-type]
            documents=docs,
            metadatas=metas,  # type: ignore[arg-type]
        )
        return ids

    def query(
        self,
        query_embedding: list[float],
        *,
        top_k: int = 20,
        document_ids: list[str] | None = None,
    ) -> list[VectorSearchMatch]:
        if document_ids is not None and len(document_ids) == 0:
            return []
        total_count = self._collection.count()
        if total_count == 0:
            return []

        n_results = min(top_k, total_count)
        where_filter: dict[str, Any] | None = None
        if document_ids is not None:
            where_filter = {"document_id": {"$in": document_ids}}

        raw = self._collection.query(
            query_embeddings=[query_embedding],  # type: ignore[arg-type]
            n_results=n_results,
            where=where_filter,
            include=["documents", "metadatas", "distances"],
        )

        ids_list = (raw.get("ids") or [[]])[0]
        docs_list = (raw.get("documents") or [[]])[0]
        metas_list = (raw.get("metadatas") or [[]])[0]
        dists_list = (raw.get("distances") or [[]])[0]

        matches: list[VectorSearchMatch] = []
        for cid, txt, meta, dist in zip(ids_list, docs_list, metas_list, dists_list, strict=False):
            meta_dict = meta or {}
            raw_pg = meta_dict.get("page_no", 0)
            pg = int(raw_pg) if isinstance(raw_pg, (int, float, str)) else 0
            raw_chunk = meta_dict.get("chunk_no", 0)
            chunk_no = int(raw_chunk) if isinstance(raw_chunk, (int, float, str)) else 0
            matches.append(
                VectorSearchMatch(
                    chroma_id=str(cid),
                    document_id=str(meta_dict.get("document_id", "")),
                    chunk_no=chunk_no,
                    page_no=pg if pg > 0 else None,
                    text=str(txt or ""),
                    distance=float(dist),
                )
            )
        return matches


def get_embedder(settings: Settings | None = None) -> Embedder:
    """Build the configured Embedder instance."""
    cfg = settings or get_settings()
    if cfg.embedder_provider == "hash":
        return DeterministicHashEmbedder(dim=cfg.embedding_dim)
    if cfg.embedder_provider == "gemini" and cfg.gemini_api_key:
        return GeminiEmbedder(
            api_key=cfg.gemini_api_key,
            model_name=cfg.embedding_model,
            dim=cfg.embedding_dim,
        )
    return SentenceTransformerEmbedder(model_name=cfg.embedding_model, dim=cfg.embedding_dim)


def get_vector_store(settings: Settings | None = None) -> ChromaVectorStore:
    """Build the configured persistent ChromaVectorStore."""
    cfg = settings or get_settings()
    return ChromaVectorStore(
        persist_dir=cfg.chroma_persist_dir,
        collection_name=cfg.chroma_collection_name,
    )
