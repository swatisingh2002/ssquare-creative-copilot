"""Maps an approved Copilot plan onto ssquare studio's ProjectDocument (schema v2).

Rules (documented in docs/ssquare-integration.md):
- The template document is deep-copied; nothing outside the declared slots changes.
- Slide 1 uses the template's first page, the last slide uses its last page (when the template
  has 3+ pages), middle slides cycle through the middle pages. Cloned pages get fresh,
  deterministic page and layer ids.
- Templates with panoramic spans keep their exact page sequence: they cannot be cloned or cut,
  so the slide count must equal the template's page count.
- Text goes into text slots by role: title -> largest quick-customise slot, body -> next
  largest multi-line slot, kicker -> smallest slot. Text is never longer than the slot's max_chars.
- User media is placed by asset id only, into image slots in order. No URLs or bytes.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field

from .errors import InvalidRequest
from .models import ProjectDocument, TemplateDetail, TextSlot


@dataclass(frozen=True)
class DraftSlide:
    title: str
    body: str | None = None
    kicker: str | None = None
    media_asset_ids: tuple[str, ...] = ()


@dataclass
class MappingReport:
    pages: list[dict] = field(default_factory=list)
    defaults_kept: list[str] = field(default_factory=list)
    truncated: list[str] = field(default_factory=list)


_HINTS = {
    "kicker": ("kicker", "eyebrow", "label", "tag", "date", "hint", "chip", "number", "page"),
    "body": ("body", "caption", "description", "subtitle", "text", "note", "story", "copy"),
    "title": ("title", "headline", "heading", "name", "quote"),
}


def _roles(slots: list[TextSlot]) -> dict[str, TextSlot]:
    """Assign title/body/kicker roles: slot-name hints first, then size."""
    cands = [s for s in slots if s.quick_customise] or list(slots)
    roles: dict[str, TextSlot] = {}
    taken: set[str] = set()
    for role in ("kicker", "body", "title"):
        hits = [s for s in cands if s.layer_id not in taken and any(h in s.name.lower() for h in _HINTS[role])]
        if role == "kicker":
            hits = [s for s in hits if not any(h in s.name.lower() for h in _HINTS["title"])]
        if hits:
            pick = (max(hits, key=lambda s: (s.font_size, s.layer_id)) if role == "title"
                    else max(hits, key=lambda s: (s.max_chars, s.layer_id)) if role == "body"
                    else min(hits, key=lambda s: (s.font_size, s.layer_id)))
            roles[role] = pick
            taken.add(pick.layer_id)
    rest = sorted((s for s in cands if s.layer_id not in taken), key=lambda s: (-s.font_size, s.layer_id))
    for role in ("title", "body", "kicker"):
        if role not in roles and rest:
            roles[role] = rest.pop(0) if role == "title" else (
                max(rest, key=lambda s: s.max_chars) if role == "body" else min(rest, key=lambda s: s.font_size))
            rest = [s for s in rest if s.layer_id != roles[role].layer_id]
    return roles


def page_plan(template: TemplateDetail, slide_count: int) -> list[int]:
    n = len(template.pages)
    has_spans = bool(template.document.spans)
    if slide_count < 1:
        raise InvalidRequest("slide_count must be at least 1")
    if has_spans and slide_count != n:
        raise InvalidRequest(f"template {template.id} joins its {n} pages panoramically; it needs exactly {n} slides")
    if slide_count <= n:
        if slide_count == n or n < 3 or slide_count == 1:
            return list(range(slide_count))
        return list(range(slide_count - 1)) + [n - 1]
    middle = list(range(1, n - 1)) if n >= 3 else list(range(n))
    plan = [0]
    i = 0
    while len(plan) < slide_count - (1 if n >= 3 else 0):
        plan.append(middle[i % len(middle)])
        i += 1
    if n >= 3:
        plan.append(n - 1)
    return plan


def build_document(template: TemplateDetail, slides: list[DraftSlide]) -> tuple[ProjectDocument, MappingReport]:
    plan = page_plan(template, len(slides))
    src = template.document.model_dump(exclude_none=True)
    report = MappingReport()
    pages_out = []
    used_ids: dict[str, int] = {}
    keep_ids = bool(template.document.spans)
    for out_idx, (tpl_idx, slide) in enumerate(zip(plan, slides, strict=True)):
        page = copy.deepcopy(src["pages"][tpl_idx])
        slots = template.pages[tpl_idx]
        suffix = ""
        count = used_ids.get(page["id"], 0)
        used_ids[page["id"]] = count + 1
        if count and not keep_ids:
            suffix = f"_c{count}"
            page["id"] = f"{page['id']}{suffix}"
            for layer in page["layers"]:
                layer["id"] = f"{layer['id']}{suffix}"
        roles = _roles(slots.text_slots)
        fills = {"title": slide.title, "body": slide.body, "kicker": slide.kicker}
        filled: dict[str, str] = {}
        for role, slot in roles.items():
            text = fills.get(role)
            if not text:
                continue
            if len(text) > slot.max_chars:
                report.truncated.append(f"slide {out_idx + 1} {role}")
                text = text[: max(1, slot.max_chars - 1)].rstrip() + "…"
            filled[slot.layer_id + suffix] = text
        for slot in slots.text_slots:
            if slot.quick_customise and slot.layer_id + suffix not in filled:
                report.defaults_kept.append(f"slide {out_idx + 1}: {slot.name}")
        media = list(slide.media_asset_ids)
        image_ids = [s.layer_id + suffix for s in slots.image_slots if not s.spans_pages]
        placed: dict[str, str] = dict(zip(image_ids, media, strict=False))
        for layer in page["layers"]:
            if layer["id"] in filled:
                layer["text"]["content"] = filled[layer["id"]]
            if layer["id"] in placed:
                layer["asset_id"] = placed[layer["id"]]
        for z, layer in enumerate(page["layers"]):
            layer["z_index"] = z
        report.pages.append({"slide": out_idx + 1, "template_page": tpl_idx + 1, "page_id": page["id"],
                             "text_filled": sorted(filled), "media_placed": placed})
        pages_out.append(page)
    doc = copy.deepcopy(src)
    doc["pages"] = pages_out
    doc["project_type"] = template.project_type if len(slides) == 1 or template.project_type != "design" else "carousel"
    doc["metadata"] = {"created_from_template_id": template.id,
                       "created_from_template_version": template.current_version}
    return ProjectDocument.model_validate(doc), report
