"""Turn catalogue templates and guidelines into normalised, versioned retrieval documents."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from importlib import resources
from typing import Any

from ssquare_adapter.catalogue import all_templates, catalogue_version

from ..guardrails.injection import scan_for_injection

GUIDELINES_VERSION = "guidelines-2026-12-17.1"


@dataclass
class SourceDocument:
    source_id: str
    doc_type: str
    source_version: str
    title: str
    chunks: list[str]
    category: str | None = None
    style: str | None = None
    project_type: str | None = None
    aspect: str | None = None
    page_count: int | None = None
    tags: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    @property
    def content(self) -> str:
        return "\n\n".join(self.chunks)

    @property
    def content_hash(self) -> str:
        body = json.dumps({"t": self.title, "c": self.chunks, "m": self.meta, "tags": self.tags}, sort_keys=True)
        return hashlib.sha256(body.encode()).hexdigest()


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def template_documents(templates=None) -> list[SourceDocument]:
    docs = []
    version = catalogue_version()
    for t in templates if templates is not None else all_templates():
        text_slots = sum(len(p.text_slots) for p in t.pages)
        photo_slots = sum(len(p.image_slots) for p in t.pages)
        dc = t.design_characteristics
        features = []
        if dc.get("spans"):
            features.append("seamless panoramic photos that run across pages")
        if dc.get("has_vector_stickers"):
            features.append("editable vector stickers")
        main = _clean(
            f"{t.name}. {t.description} Category: {t.category}. Style: {t.style}. "
            f"Format: {t.project_type}, {t.page_count} page{'s' if t.page_count > 1 else ''}, "
            f"{t.width}x{t.height} {t.aspect}. Tags: {', '.join(t.tags)}. "
            f"Good for: {', '.join(t.intended_use_cases)}.")
        design = _clean(
            f"Design of {t.name}: fonts {', '.join(t.font_families)}; palette {', '.join(t.palette)}; "
            f"{text_slots} editable text areas and {photo_slots} replaceable photo slots"
            + (f"; {', '.join(features)}" if features else "") + ".")
        flags = scan_for_injection(t.description + " " + t.name)
        docs.append(SourceDocument(
            source_id=t.id, doc_type="template", source_version=version, title=t.name, chunks=[main, design],
            category=t.category, style=t.style, project_type=t.project_type, aspect=t.aspect,
            page_count=t.page_count, tags=list(t.tags),
            meta={"source": "studio_catalogue", "has_spans": bool(dc.get("spans")), "popularity": t.popularity,
                  "intended_use_cases": t.intended_use_cases, "font_families": t.font_families,
                  "palette": t.palette, "thumbnail_url": (t.thumbnail_urls or [None])[0],
                  "injection_flags": flags, "width": t.width, "height": t.height}))
    return docs


def guideline_documents() -> list[SourceDocument]:
    text = resources.files("copilot_api.rag.data").joinpath("creative_guidelines.md").read_text("utf-8")
    docs = []
    for section in re.split(r"\n## ", text)[1:]:
        title, _, body = section.partition("\n")
        slug = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")
        docs.append(SourceDocument(source_id=f"guide_{slug}", doc_type="guideline", source_version=GUIDELINES_VERSION,
                                   title=title.strip(), chunks=[_clean(body)],
                                   meta={"source": "copilot_guidelines", "injection_flags": scan_for_injection(body)}))
    return docs
