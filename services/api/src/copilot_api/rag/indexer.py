"""Idempotent indexing: unchanged documents are skipped by content hash; changed ones replace the old
active version (kept inactive for audit); embeddings are keyed by (document, chunk, model)."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..db.models import TemplateDocument, TemplateEmbedding
from .embeddings import Embedder
from .normalise import SourceDocument, guideline_documents, template_documents

log = logging.getLogger(__name__)


@dataclass
class IndexStats:
    inserted: int = 0
    unchanged: int = 0
    replaced: int = 0
    deactivated: int = 0
    embedded_chunks: int = 0
    quarantined: int = 0


async def index_documents(session: AsyncSession, docs: list[SourceDocument], embedder: Embedder,
                          deactivate_missing_types: tuple[str, ...] = ()) -> IndexStats:
    stats = IndexStats()
    seen: set[str] = set()
    for d in docs:
        seen.add(d.source_id)
        existing = (await session.execute(select(TemplateDocument).where(
            TemplateDocument.source_id == d.source_id, TemplateDocument.is_active))).scalar_one_or_none()
        if existing and existing.content_hash == d.content_hash:
            row = existing
            stats.unchanged += 1
        else:
            if existing:
                existing.is_active = False
                stats.replaced += 1
                await session.flush()
            prior = (await session.execute(select(TemplateDocument).where(
                TemplateDocument.source_id == d.source_id, TemplateDocument.content_hash == d.content_hash))
            ).scalar_one_or_none()
            if prior:
                prior.is_active = True
                row = prior
            else:
                row = TemplateDocument(source_id=d.source_id, doc_type=d.doc_type, source_version=d.source_version,
                                       content_hash=d.content_hash, title=d.title, category=d.category,
                                       style=d.style, project_type=d.project_type, aspect=d.aspect,
                                       page_count=d.page_count, tags=d.tags, meta=d.meta, content=d.content)
                session.add(row)
                stats.inserted += 1 if not existing else 0
            await session.flush()
        if d.meta.get("injection_flags"):
            stats.quarantined += 1
        have = set((await session.execute(select(TemplateEmbedding.chunk_index).where(
            TemplateEmbedding.document_id == row.id, TemplateEmbedding.embedding_model == embedder.model_id))
        ).scalars())
        todo = [(i, c) for i, c in enumerate(d.chunks) if i not in have]
        if todo:
            vecs = await embedder.embed([f"{d.title}. {c}" for _, c in todo])
            for (i, c), v in zip(todo, vecs, strict=True):
                session.add(TemplateEmbedding(document_id=row.id, chunk_index=i, chunk_text=c,
                                              embedding_model=embedder.model_id, embedding=v))
            stats.embedded_chunks += len(todo)
    for dt in deactivate_missing_types:
        res = await session.execute(update(TemplateDocument).where(
            TemplateDocument.doc_type == dt, TemplateDocument.is_active,
            TemplateDocument.source_id.not_in(seen)).values(is_active=False))
        stats.deactivated += res.rowcount or 0
    return stats


async def index_catalogue(session: AsyncSession, embedder: Embedder) -> IndexStats:
    stats = await index_documents(session, template_documents() + guideline_documents(), embedder,
                                  deactivate_missing_types=("template", "guideline"))
    log.info("rag index", extra={"stats": stats.__dict__, "embedding_model": embedder.model_id})
    return stats
