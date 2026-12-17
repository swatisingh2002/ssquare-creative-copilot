"""Hybrid template retrieval: metadata filters + PostgreSQL full-text + pgvector, fused with RRF,
then a transparent metadata reranker. Every candidate carries its source document ids."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import Select, func, literal, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import TemplateDocument, TemplateEmbedding
from ..observability.tracing import span
from .embeddings import Embedder, tokens

ALLOWED_SOURCES = ("studio_catalogue", "copilot_guidelines")
RRF_K = 60


@dataclass
class RetrievalFilters:
    project_types: list[str] | None = None
    aspect: str | None = None
    styles: list[str] | None = None  # soft (rerank), not hard


@dataclass
class Candidate:
    source_id: str
    document_id: str
    title: str
    doc_type: str
    category: str | None
    style: str | None
    project_type: str | None
    aspect: str | None
    page_count: int | None
    tags: list[str]
    meta: dict[str, Any]
    fts_rank: int | None = None
    vec_rank: int | None = None
    fts_score: float = 0.0
    vec_score: float = 0.0
    fused: float = 0.0
    final: float = 0.0
    matched_terms: list[str] = field(default_factory=list)
    rerank_notes: list[str] = field(default_factory=list)


@dataclass
class RetrievalResult:
    candidates: list[Candidate]
    timings_ms: dict[str, int]
    counts: dict[str, int]
    embedding_model: str


def _tsquery(text: str) -> str | None:
    toks = sorted({t for t in tokens(text) if len(t) > 2 and t.isalnum()})
    return " | ".join(toks[:24]) if toks else None


def _base(doc_type: str, f: RetrievalFilters) -> Select:
    q = select(TemplateDocument).where(TemplateDocument.is_active, TemplateDocument.doc_type == doc_type,
                                       TemplateDocument.meta["source"].astext.in_(ALLOWED_SOURCES),
                                       # quarantined documents never reach a prompt
                                       func.jsonb_array_length(TemplateDocument.meta["injection_flags"]) == 0)
    if f.project_types:
        q = q.where(TemplateDocument.project_type.in_(f.project_types))
    if f.aspect:
        q = q.where(TemplateDocument.aspect == f.aspect)
    return q


class HybridRetriever:
    def __init__(self, embedder: Embedder, fts_k: int = 30, vec_k: int = 30) -> None:
        self.embedder, self.fts_k, self.vec_k = embedder, fts_k, vec_k

    async def search(self, session: AsyncSession, query: str, filters: RetrievalFilters, k: int = 5,
                     doc_type: str = "template", rerank: bool = True, want_pages: int | None = None,
                     want_format: str | None = None, mode: str = "hybrid") -> RetrievalResult:
        timings: dict[str, int] = {}
        cands: dict[str, Candidate] = {}

        def cand(d: TemplateDocument) -> Candidate:
            if d.source_id not in cands:
                cands[d.source_id] = Candidate(
                    source_id=d.source_id, document_id=str(d.id), title=d.title, doc_type=d.doc_type,
                    category=d.category, style=d.style, project_type=d.project_type, aspect=d.aspect,
                    page_count=d.page_count, tags=list(d.tags), meta=dict(d.meta))
            return cands[d.source_id]

        with span("rag.search", {"rag.query_len": len(query), "rag.mode": mode, "rag.doc_type": doc_type}) as sp:
            tq = _tsquery(query)
            t0 = time.perf_counter()
            if tq and mode in ("hybrid", "keyword"):
                tsq = func.to_tsquery("english", tq)
                rank = func.ts_rank_cd(TemplateDocument.tsv, tsq).label("rank")
                q = _base(doc_type, filters).add_columns(rank).where(TemplateDocument.tsv.op("@@")(tsq)) \
                    .order_by(rank.desc(), TemplateDocument.source_id).limit(self.fts_k)
                for i, (d, r) in enumerate((await session.execute(q)).all(), start=1):
                    c = cand(d)
                    c.fts_rank, c.fts_score = i, float(r)
                    qtok = set(tokens(query))
                    c.matched_terms = sorted(qtok & set(tokens(d.title + " " + " ".join(d.tags))))[:5]
            timings["fts"] = int((time.perf_counter() - t0) * 1000)
            t0 = time.perf_counter()
            if mode in ("hybrid", "vector"):
                [qv] = await self.embedder.embed([query])
                dist = TemplateEmbedding.embedding.cosine_distance(qv)
                inner = (select(TemplateEmbedding.document_id, func.min(dist).label("d"))
                         .where(TemplateEmbedding.embedding_model == self.embedder.model_id)
                         .group_by(TemplateEmbedding.document_id).subquery())
                q = _base(doc_type, filters).join(inner, inner.c.document_id == TemplateDocument.id) \
                    .add_columns(inner.c.d).order_by(inner.c.d, TemplateDocument.source_id).limit(self.vec_k)
                for i, (d, dd) in enumerate((await session.execute(q)).all(), start=1):
                    c = cand(d)
                    c.vec_rank, c.vec_score = i, 1 - float(dd)
            timings["vector"] = int((time.perf_counter() - t0) * 1000)
            for c in cands.values():
                c.fused = sum(1 / (RRF_K + r) for r in (c.fts_rank, c.vec_rank) if r)
                c.final = c.fused
                if rerank and doc_type == "template":
                    self._rerank(c, filters, want_pages, want_format)
            ranked = sorted(cands.values(), key=lambda c: (-c.final, c.source_id))[:k]
            sp.set_attribute("rag.candidates", len(cands))
            sp.set_attribute("rag.returned", len(ranked))
            counts = {"fts": sum(1 for c in cands.values() if c.fts_rank), "vector": sum(
                1 for c in cands.values() if c.vec_rank), "fused": len(cands)}
            _ = literal  # keep import used for type checkers
            return RetrievalResult(ranked, timings, counts, self.embedder.model_id)

    @staticmethod
    def _rerank(c: Candidate, f: RetrievalFilters, want_pages: int | None, want_format: str | None) -> None:
        """Small, explainable boosts on top of RRF (max RRF for rank 1 in both lists ≈ 0.033)."""
        b = 0.0
        if want_format == "carousel":
            if c.project_type == "carousel":
                b += 0.012
                c.rerank_notes.append("format match: carousel")
            else:
                b -= 0.01
        elif want_format in ("post", "story") and c.project_type == "design":
            b += 0.008
            c.rerank_notes.append("format match: single design")
        elif want_format == "collage" and c.project_type == "collage":
            b += 0.012
            c.rerank_notes.append("format match: collage")
        if f.styles and c.style in f.styles:
            b += 0.008
            c.rerank_notes.append(f"style match: {c.style}")
        if want_pages and c.project_type == "carousel" and c.page_count:
            if c.meta.get("has_spans") and c.page_count != want_pages:
                b -= 0.012
                c.rerank_notes.append("panoramic pages cannot be extended")
            elif c.page_count >= 3:
                b += 0.002
        b += 0.002 * (float(c.meta.get("popularity", 50)) / 100)
        c.final = c.fused + b
