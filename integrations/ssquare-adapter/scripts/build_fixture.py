"""Turn the raw studio export into the Copilot's versioned catalogue fixture.

Usage: python build_fixture.py catalogue.raw.json <studio-git-sha>

Keeps only *published* templates, derives search metadata (editable elements, aspect,
intended use cases, design characteristics) and writes
src/ssquare_adapter/fixtures/studio_catalogue.json. Deterministic: same input, same output.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "src" / "ssquare_adapter" / "fixtures" / "studio_catalogue.json"

# Copilot-authored curation: what each category is typically used for. Combined with tags below.
CATEGORY_USES = {
    "cat_lifestyle": ["everyday moments", "personal photo posts", "weekend recap"],
    "cat_travel": ["trip recap", "travel diary", "destination highlights"],
    "cat_celebrations": ["birthday", "anniversary", "party recap"],
    "cat_indian_culture": ["festival greeting", "wedding", "Indian travel and culture"],
    "cat_editorial": ["photo story", "portfolio", "magazine-style post"],
    "cat_scrapbook": ["memories", "photo dump", "handmade collage"],
    "cat_typography": ["quote post", "announcement", "text-led post"],
    "cat_events": ["event promotion", "invitation", "night out"],
    "cat_business": ["product launch", "small business promotion", "offer or menu"],
}
TAG_USES = {
    "travel": "travel diary", "trip": "trip recap", "food": "food guide", "dump": "photo dump",
    "quote": "quote post", "birthday": "birthday", "wedding": "wedding", "diwali": "festival greeting",
    "festive": "festival greeting", "event": "event promotion", "product": "product launch",
    "menu": "menu or price list", "recap": "monthly or event recap", "story": "Instagram story",
    "carousel": "Instagram carousel", "collage": "photo collage", "panorama": "panoramic swipe carousel",
    "date": "date night", "friends": "friends trip",
}


def aspect(w: int, h: int) -> str:
    r = w / h
    if abs(r - 1) < 0.05:
        return "square"
    if r < 0.6:
        return "story"
    if r < 1:
        return "portrait"
    return "landscape"


def editable_elements(t: dict) -> dict:
    text_ids = set(t["editable_text_layer_ids"])
    image_ids = set(t["placeholder_image_layer_ids"])
    pages = []
    for idx, page in enumerate(t["document"]["pages"]):
        texts, images = [], []
        for layer in page["layers"]:
            if layer["type"] == "text":
                tr = layer["transform"]
                fs = layer["text"]["font_size"]
                lines = max(1, round(tr["height"] / (fs * layer["text"]["line_height"])))
                per_line = max(4, int(tr["width"] / (fs * 0.55)))
                texts.append({
                    "layer_id": layer["id"],
                    "name": layer.get("name") or layer["id"],
                    "default_text": layer["text"]["content"],
                    "font_family": layer["text"]["font_family"],
                    "font_size": fs,
                    "max_chars": max(len(layer["text"]["content"]), per_line * lines),
                    "quick_customise": layer["id"] in text_ids,
                })
            elif layer["type"] == "image" and (layer["id"] in image_ids or layer.get("span_id")):
                images.append({"layer_id": layer["id"], "name": layer.get("name") or layer["id"],
                               "spans_pages": bool(layer.get("span_id"))})
        pages.append({"page_index": idx, "page_id": page["id"], "text_slots": texts, "image_slots": images})
    return {"pages": pages}


def main() -> None:
    raw = json.loads(Path(sys.argv[1]).read_text())
    sha = sys.argv[2]
    cats = {c["id"]: c for c in raw["categories"]}
    templates = []
    for t in sorted(raw["templates"], key=lambda x: x["id"]):
        if t["status"] != "published":
            continue
        uses = list(CATEGORY_USES.get(t["category_id"], []))
        for tag in t["tags"]:
            u = TAG_USES.get(tag)
            if u and u not in uses:
                uses.append(u)
        if t["project_type"] == "carousel" and "Instagram carousel" not in uses:
            uses.append("Instagram carousel")
        templates.append({
            "id": t["id"], "slug": t["slug"], "name": t["name"], "description": t["description"],
            "category_id": t["category_id"], "category": cats[t["category_id"]]["name"],
            "style": t["style"], "project_type": t["project_type"], "width": t["width"], "height": t["height"],
            "aspect": aspect(t["width"], t["height"]), "page_count": t["page_count"], "tags": t["tags"],
            "palette": t["palette"], "font_families": t["font_families"], "featured": t["featured"],
            "popularity": t["popularity"], "current_version": t["current_version"],
            "published_at": t["published_at"], "thumbnail_urls": t["thumbnail_urls"],
            "intended_use_cases": uses,
            "design_characteristics": {
                "spans": len(t["document"].get("spans") or []),
                "background": t["document"]["canvas"]["background"],
                "has_vector_stickers": any(
                    (layer.get("shape") or {}).get("kind") == "vector"
                    for p in t["document"]["pages"] for layer in p["layers"]),
            },
            "editable_elements": editable_elements(t),
            "document": t["document"],
        })
    body = {
        "fixture_version": "2026-12-17.1",
        "source": {"repository": "ssquare-studio", "commit": sha, "exporter": "scripts/export-studio-catalogue.ts",
                   "note": "Published templates only. Every image, sticker and caption is original to ssquare studio."},
        "categories": sorted(raw["categories"], key=lambda c: c["sort_order"]),
        "templates": templates,
        "studio_media": raw["assets"],
    }
    body["content_hash"] = hashlib.sha256(json.dumps(templates, sort_keys=True).encode()).hexdigest()
    OUT.write_text(json.dumps(body, indent=1, sort_keys=False) + "\n")
    print(f"wrote {len(templates)} templates to {OUT}")


if __name__ == "__main__":
    main()
