"""Loads the versioned studio catalogue fixture (published templates only)."""

from __future__ import annotations

import json
from functools import lru_cache
from importlib import resources
from typing import Any

from .models import PageSlots, TemplateDetail, TemplateSummary


@lru_cache(maxsize=1)
def load_raw() -> dict[str, Any]:
    text = resources.files("ssquare_adapter.fixtures").joinpath("studio_catalogue.json").read_text("utf-8")
    return json.loads(text)


def catalogue_version() -> str:
    raw = load_raw()
    return f"{raw['fixture_version']}+{raw['content_hash'][:12]}"


def _summary_fields(t: dict[str, Any]) -> dict[str, Any]:
    return {k: t[k] for k in TemplateSummary.model_fields if k in t}


@lru_cache(maxsize=1)
def all_templates() -> tuple[TemplateDetail, ...]:
    out = []
    for t in load_raw()["templates"]:
        out.append(TemplateDetail(
            **_summary_fields(t),
            design_characteristics=t["design_characteristics"],
            pages=[PageSlots(**p) for p in t["editable_elements"]["pages"]],
            document=t["document"],
        ))
    return tuple(out)


def template_by_id(template_id: str) -> TemplateDetail | None:
    for t in all_templates():
        if t.id == template_id:
            return t
    return None


def categories() -> list[dict[str, Any]]:
    return list(load_raw()["categories"])
