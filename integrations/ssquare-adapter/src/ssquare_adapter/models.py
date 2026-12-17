"""Typed contract shared by every ssquare studio adapter.

The project document models mirror ssquare studio's canonical, renderer-independent
`ProjectDocument` (editor-core/document/types.ts, schema_version 2). Documents may only
reference media by `asset_id`: no image bytes, URLs, signed URLs or tokens.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ProjectType = Literal["photo", "design", "collage", "carousel"]
TemplateStyle = Literal["minimal", "editorial", "modern", "playful", "retro", "cinematic", "handmade", "bold"]
Aspect = Literal["square", "portrait", "story", "landscape"]

STUDIO_SCHEMA_VERSION = 2
_ID = r"^[A-Za-z0-9_\-:.]{1,80}$"
_FORBIDDEN_VALUE = re.compile(r"(data:[a-z]+/|https?://|blob:|bearer\s|x-amz-|signature=|token=)", re.I)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- project document (studio schema v2)
class Background(_Strict):
    type: Literal["solid", "gradient"]
    value: str = Field(max_length=120)


class Transform(_Strict):
    x: float
    y: float
    width: float = Field(ge=0)
    height: float = Field(ge=0)
    rotation: float = 0
    flip_x: bool | None = None
    flip_y: bool | None = None


class Crop(_Strict):
    x: float = Field(ge=-0.001, le=1.001)
    y: float = Field(ge=-0.001, le=1.001)
    width: float = Field(gt=0, le=1.001)
    height: float = Field(gt=0, le=1.001)


class TextStyle(_Strict):
    content: str = Field(max_length=2000)
    font_family: str = Field(max_length=80)
    font_size: float = Field(gt=0, le=1000)
    font_weight: int = Field(ge=100, le=1000)
    color: str = Field(max_length=40)
    alignment: Literal["left", "center", "right"]
    line_height: float = Field(gt=0, le=5)
    letter_spacing: float | None = None


class ShapeStyle(_Strict):
    kind: Literal["rectangle", "circle", "line", "vector"]
    fill: str = Field(max_length=40)
    stroke: str | None = Field(default=None, max_length=40)
    stroke_width: float | None = None
    corner_radius: float | None = None
    vector_id: str | None = Field(default=None, pattern=_ID)


class Adjustments(_Strict):
    brightness: float
    contrast: float
    saturation: float


class FilterRef(_Strict):
    id: str = Field(max_length=40)
    intensity: float


class Layer(_Strict):
    id: str = Field(pattern=_ID)
    name: str | None = Field(default=None, max_length=120)
    type: Literal["image", "text", "shape"]
    asset_id: str | None = Field(default=None, pattern=_ID)
    cell_index: int | None = None
    visible: bool
    locked: bool
    opacity: float = Field(ge=0, le=1)
    z_index: int
    transform: Transform
    crop: Crop | None = None
    text: TextStyle | None = None
    shape: ShapeStyle | None = None
    adjustments: Adjustments | None = None
    filter: FilterRef | None = None
    span_id: str | None = Field(default=None, pattern=_ID)

    @model_validator(mode="after")
    def _payload_matches_type(self) -> Layer:
        if self.type == "text" and self.text is None:
            raise ValueError(f"text layer {self.id} has no text style")
        if self.type == "shape" and self.shape is None:
            raise ValueError(f"shape layer {self.id} has no shape style")
        return self


class Page(_Strict):
    id: str = Field(pattern=_ID)
    layers: list[Layer] = Field(max_length=200)


class SpanPageRef(_Strict):
    page_id: str = Field(pattern=_ID)
    offset_x: float
    layer_id: str = Field(pattern=_ID)


class SpanFrame(_Strict):
    x: float
    y: float
    width: float
    height: float


class SpanImage(_Strict):
    id: str = Field(pattern=_ID)
    name: str | None = None
    asset_id: str = Field(pattern=_ID)
    transform: SpanFrame
    crop: Crop
    adjustments: Adjustments | None = None
    filter: FilterRef | None = None
    opacity: float
    visible: bool
    locked: bool
    pages: list[SpanPageRef]


class Canvas(_Strict):
    width: int = Field(gt=0, le=8000)
    height: int = Field(gt=0, le=8000)
    background: Background


class CollageConfig(_Strict):
    layout_id: str
    spacing: float
    corner_radius: float
    border_width: float
    border_color: str


class DocumentMetadata(_Strict):
    created_from_template_id: str | None = None
    created_from_template_version: int | None = None


class ProjectDocument(_Strict):
    schema_version: int = Field(ge=1, le=STUDIO_SCHEMA_VERSION)
    project_type: ProjectType
    canvas: Canvas
    collage: CollageConfig | None = None
    pages: list[Page] = Field(min_length=1, max_length=20)
    spans: list[SpanImage] | None = None
    metadata: DocumentMetadata | None = None

    @model_validator(mode="after")
    def _no_binaries_urls_or_secrets(self) -> ProjectDocument:
        """Project JSON must never carry image bytes, URLs, signed URLs or tokens."""

        def walk(v: Any) -> None:
            if isinstance(v, str):
                if _FORBIDDEN_VALUE.search(v):
                    raise ValueError("project document contains a URL, binary data or credential-like value")
            elif isinstance(v, dict):
                for x in v.values():
                    walk(x)
            elif isinstance(v, list):
                for x in v:
                    walk(x)

        walk(self.model_dump())
        page_ids = [p.id for p in self.pages]
        if len(set(page_ids)) != len(page_ids):
            raise ValueError("duplicate page ids")
        return self


# ---------------------------------------------------------------- catalogue
class TextSlot(BaseModel):
    layer_id: str
    name: str
    default_text: str
    font_family: str
    font_size: float
    max_chars: int
    quick_customise: bool


class ImageSlot(BaseModel):
    layer_id: str
    name: str
    spans_pages: bool = False


class PageSlots(BaseModel):
    page_index: int
    page_id: str
    text_slots: list[TextSlot]
    image_slots: list[ImageSlot]


class TemplateSummary(BaseModel):
    id: str
    slug: str
    name: str
    description: str
    category_id: str
    category: str
    style: TemplateStyle
    project_type: ProjectType
    width: int
    height: int
    aspect: Aspect
    page_count: int
    tags: list[str]
    palette: list[str]
    font_families: list[str]
    featured: bool
    popularity: int
    current_version: int
    intended_use_cases: list[str]
    thumbnail_urls: list[str] | None = None


class TemplateDetail(TemplateSummary):
    design_characteristics: dict[str, Any]
    pages: list[PageSlots]
    document: ProjectDocument


class TemplateQuery(BaseModel):
    text: str | None = Field(default=None, max_length=300)
    category_id: str | None = None
    style: TemplateStyle | None = None
    project_type: ProjectType | None = None
    aspect: Aspect | None = None
    limit: int = Field(default=10, ge=1, le=50)


# ---------------------------------------------------------------- projects and media
class UserContext(BaseModel):
    """Who the adapter acts for. `studio_user_id` is derived server-side from the session, never from input."""

    studio_user_id: str = Field(pattern=_ID)
    access_token: str | None = Field(default=None, repr=False, exclude=True)


class ProjectSummary(BaseModel):
    id: str
    name: str
    project_type: ProjectType
    width: int
    height: int
    page_count: int
    revision: int
    status: Literal["draft", "active", "archived"]
    created_at: datetime
    updated_at: datetime
    created_from_template_id: str | None = None
    created_by_copilot: bool = False


class ProjectDetail(ProjectSummary):
    document: ProjectDocument


class MediaMetadata(BaseModel):
    id: str
    original_filename: str
    mime_type: str
    width: int
    height: int
    size_bytes: int
    tags: list[str] = []
    created_at: datetime


class CopilotSource(_Strict):
    workflow_run_id: str = Field(max_length=64)
    proposal_version: int = Field(ge=1)
    approval_id: str = Field(max_length=64)


class ProjectDraftCreate(_Strict):
    name: str = Field(min_length=1, max_length=120)
    template_id: str = Field(pattern=_ID)
    template_version: int = Field(ge=1)
    document: ProjectDocument
    source: CopilotSource

    @field_validator("name")
    @classmethod
    def _clean_name(cls, v: str) -> str:
        return " ".join(v.split())


class DraftPatch(_Strict):
    """Fields of a Copilot-created draft the Copilot may change. Nothing else is writable."""

    name: str | None = Field(default=None, min_length=1, max_length=120)
    text_updates: dict[str, str] | None = Field(default=None, description="layer_id -> new text")

    @field_validator("text_updates")
    @classmethod
    def _bounded(cls, v: dict[str, str] | None) -> dict[str, str] | None:
        if v is not None and (len(v) > 100 or any(len(t) > 2000 for t in v.values())):
            raise ValueError("too many or too long text updates")
        return v


class ProjectDraftResult(BaseModel):
    project_id: str
    revision: int
    status: Literal["draft"]
    page_count: int
    name: str
    open_url_path: str = Field(description="Relative path in ssquare studio, e.g. /app/design/<id>")
    is_mock: bool
    created: bool = Field(description="False when an idempotent replay returned an existing draft")


class AdapterInfo(BaseModel):
    name: str
    is_mock: bool
    catalogue_version: str
    base_url: str | None = None
