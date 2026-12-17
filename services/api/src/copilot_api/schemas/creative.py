"""Structured outputs of every agent. Each is validated before it reaches another agent or a tool."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ContentFormat = Literal["carousel", "post", "story", "collage", "unknown"]
Intent = Literal["create_content", "revise_content", "list_projects", "general_question", "save_preference",
                 "unsupported"]
Style = Literal["minimal", "editorial", "modern", "playful", "retro", "cinematic", "handmade", "bold"]
HEX = r"^#[0-9A-Fa-f]{6}$"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IntentClassification(_Model):
    intent: Intent
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(max_length=200, description="One short user-safe sentence.")


class MissingInfo(_Model):
    field: Literal["content_format", "topic", "slide_count", "audience", "tone", "photos"]
    question: str = Field(max_length=200)
    essential: bool


class CreativeBrief(_Model):
    """What the user wants, in a form the other agents can rely on."""

    goal: str = Field(min_length=3, max_length=300)
    content_format: ContentFormat
    platform: Literal["instagram", "generic"] = "instagram"
    topic: str | None = Field(default=None, max_length=120)
    occasion: str | None = Field(default=None, max_length=60)
    location: str | None = Field(default=None, max_length=60)
    slide_count: int | None = Field(default=None, ge=1, le=10)
    slide_count_explicit: bool = Field(default=False, description="True only if the user stated the number.")
    aspect: Literal["square", "portrait", "story", "landscape"] | None = None
    preferred_styles: list[Style] = Field(default_factory=list, max_length=3)
    mood_keywords: list[str] = Field(default_factory=list, max_length=8)
    tone: str | None = Field(default=None, max_length=60)
    audience: str | None = Field(default=None, max_length=80)
    colours: list[str] = Field(default_factory=list, max_length=5)
    uses_own_photos: bool = False
    must_include: list[str] = Field(default_factory=list, max_length=8)
    assumptions: list[str] = Field(default_factory=list, max_length=8)
    missing_info: list[MissingInfo] = Field(default_factory=list, max_length=6)
    personalised_from_memory: list[str] = Field(default_factory=list, max_length=6)

    @property
    def needs_clarification(self) -> bool:
        return any(m.essential for m in self.missing_info)

    @model_validator(mode="after")
    def _consistency(self) -> CreativeBrief:
        if self.content_format in ("post", "story") and self.slide_count not in (None, 1):
            raise ValueError("single posts and stories have exactly one slide")
        if self.content_format == "story" and self.aspect not in (None, "story"):
            raise ValueError("stories are 9:16")
        return self


class TemplateRecommendation(_Model):
    template_id: str = Field(pattern=r"^tpl_[a-z0-9_]+$")
    name: str
    rank: int = Field(ge=1, le=10)
    score: float
    page_count: int
    project_type: str
    style: str
    category: str
    reasons: list[str] = Field(min_length=1, max_length=4)
    caveats: list[str] = Field(default_factory=list, max_length=3)
    sources: list[str] = Field(min_length=1, description="Document ids that support the recommendation")
    thumbnail_url: str | None = None


class TemplateRecommendations(_Model):
    query: str
    filters: dict[str, str]
    recommendations: list[TemplateRecommendation] = Field(max_length=10)
    selected_template_id: str | None
    retrieval: dict[str, int | float | str] = Field(default_factory=dict)


class ColourSwatch(_Model):
    hex: str = Field(pattern=HEX)
    role: Literal["background", "text", "accent", "highlight"]


class DesignPlan(_Model):
    template_id: str
    composition: str = Field(max_length=300)
    layout: list[str] = Field(min_length=1, max_length=10, description="One layout note per slide group")
    colours: list[ColourSwatch] = Field(min_length=2, max_length=6)
    typography: dict[str, str] = Field(description="role -> font family, only fonts the template ships")
    photo_placement: list[str] = Field(max_length=10)
    respects_template: list[str] = Field(default_factory=list, max_length=6)

    @field_validator("typography")
    @classmethod
    def _roles(cls, v: dict[str, str]) -> dict[str, str]:
        if not v or set(v) - {"heading", "body", "accent"}:
            raise ValueError("typography roles must be heading/body/accent")
        return v


class SlideContent(_Model):
    index: int = Field(ge=1, le=10)
    purpose: Literal["cover", "story", "highlight", "tips", "closing"]
    title: str = Field(min_length=1, max_length=60)
    body: str | None = Field(default=None, max_length=220)
    kicker: str | None = Field(default=None, max_length=40)
    photo_hint: str | None = Field(default=None, max_length=120)
    media_asset_ids: list[str] = Field(default_factory=list, max_length=4)


class CarouselPlan(_Model):
    title: str = Field(min_length=1, max_length=80)
    narrative: str = Field(max_length=300)
    slides: list[SlideContent] = Field(min_length=1, max_length=10)
    caption: str = Field(max_length=600)
    hashtags: list[str] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def _ordered(self) -> CarouselPlan:
        if [s.index for s in self.slides] != list(range(1, len(self.slides) + 1)):
            raise ValueError("slides must be numbered 1..n in order")
        return self


class QualityIssue(_Model):
    code: str = Field(max_length=40)
    severity: Literal["error", "warning", "info"]
    message: str = Field(max_length=240)
    slide: int | None = None
    fixable_by: Literal["content", "design", "user", "none"] = "none"


class QualityReport(_Model):
    passed: bool
    score: float = Field(ge=0, le=1)
    checks_run: list[str]
    issues: list[QualityIssue] = Field(default_factory=list)

    @property
    def errors(self) -> list[QualityIssue]:
        return [i for i in self.issues if i.severity == "error"]


class ProjectCreationRequest(_Model):
    name: str = Field(min_length=1, max_length=120)
    template_id: str
    template_version: int = Field(ge=1)
    slide_count: int = Field(ge=1, le=10)
    slides: list[SlideContent]


class ProposedAction(_Model):
    tool: Literal["create_project_draft"]
    summary: str = Field(max_length=200)
    params: ProjectCreationRequest
    reversible: bool = True
    target_system: Literal["ssquare_mock", "ssquare_api"]


class Proposal(_Model):
    version: int = Field(ge=1)
    brief: CreativeBrief
    recommendations: TemplateRecommendations
    design: DesignPlan
    content: CarouselPlan
    quality: QualityReport
    action: ProposedAction


class ApprovalRequest(_Model):
    approval_id: str
    run_id: str
    proposal_version: int
    proposal_hash: str
    action: ProposedAction
    expires_at: str
    status: Literal["pending", "approved", "rejected", "changes_requested", "expired", "superseded", "executed"]


class ApprovalDecision(_Model):
    decision: Literal["approve", "reject", "request_changes"]
    proposal_version: int = Field(ge=1)
    note: str | None = Field(default=None, max_length=1000)
    selected_template_id: str | None = Field(default=None, pattern=r"^tpl_[a-z0-9_]+$")


class ClarificationAnswer(_Model):
    answers: dict[str, str] = Field(max_length=6)

    @field_validator("answers")
    @classmethod
    def _short(cls, v: dict[str, str]) -> dict[str, str]:
        if any(len(x) > 500 for x in v.values()):
            raise ValueError("answer too long")
        return v


class TemplateExplanation(_Model):
    template_id: str
    reasons: list[str] = Field(min_length=1, max_length=4)
    caveats: list[str] = Field(default_factory=list, max_length=3)


class TemplateExplanations(_Model):
    items: list[TemplateExplanation] = Field(max_length=10)


class QualityReviewNotes(_Model):
    issues: list[QualityIssue] = Field(default_factory=list, max_length=10)


class AssistantAnswer(_Model):
    text: str = Field(min_length=1, max_length=1500)


class ConversationSummary(_Model):
    summary: str = Field(max_length=1200)


class PreferenceExtraction(_Model):
    preferences: list[dict[str, str]] = Field(default_factory=list, max_length=5)


class ToolCall(_Model):
    tool: str = Field(max_length=60)
    arguments: dict[str, str | int] = Field(default_factory=dict)
    why: str = Field(max_length=160)


class ToolPlan(_Model):
    calls: list[ToolCall] = Field(default_factory=list, max_length=4)
